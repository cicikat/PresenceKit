"""generate_image tool: protocol-routed image generation, artifacts delivery."""
from __future__ import annotations

import json

from core import image_gen, character_image_reference
from core.model_network import make_model_http_client
from core.tools.chat_artifacts import ArtifactError, store_generated_images
from core.image_protocol.errors import GenerationError
from core.image_protocol.engine import generate
from core.image_protocol.request import Request
from core.tools.tool_result import ToolResult

_TIMEOUT_S = 120.0


async def generate_image(
    prompt: str,
    preset: str | None = None,
    width: int | None = None,
    height: int | None = None,
    reference_sha256: str | None = None,
    reference_artifact_id: str | None = None,
    use_character_reference: bool = False,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> ToolResult:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt 不能为空。")
    if len(prompt) > image_gen.MAX_PROMPT_CHARS:
        raise ValueError(f"prompt 不能超过 {image_gen.MAX_PROMPT_CHARS} 个字符。")
    has_attachment_ref = reference_sha256 is not None or reference_artifact_id is not None
    if use_character_reference and has_attachment_ref:
        raise character_image_reference.ReferenceError("角色参考图和临时参考图只能选择一种。")
    has_ref = use_character_reference or has_attachment_ref
    resolved = image_gen.resolve_preset(preset, char_id)
    if has_ref and resolved.get("supports_edits", True) is False:
        raise character_image_reference.ReferenceError(f"图像生成预设 {resolved['name']} 不支持参考图。请改用支持参考图的连接，不要取消勾选重试。")
    image_bytes: tuple[bytes, str, str] | None = None
    if use_character_reference:
        portrait = character_image_reference.read(user_id, char_id) if user_id and char_id else None
        if portrait is None:
            raise character_image_reference.ReferenceError("还没有固定角色形象参考图。请让用户上传并固定参考图，再生成自己的形象。")
        image_bytes = (portrait, "image/jpeg", "character_reference")
    elif has_attachment_ref:
        image_bytes = image_gen.image_reference_bytes(
            user_id=user_id,
            char_id=char_id,
            sha256=reference_sha256,
            artifact_id=reference_artifact_id,
        )
        if len(image_bytes[0]) > 20 * 1024 * 1024:
            raise ValueError("参考图总尺寸超过 20MB 上限。")
    result = await request_image(prompt, resolved, image_bytes=image_bytes, width=width,
                                 height=height, char_id=char_id, batch=True)
    try:
        cards = store_generated_images(result.images, user_id=user_id, char_id=char_id)
    except (ArtifactError, OSError):
        raise GenerationError("storage") from None
    files = [{k: card[k] for k in ("id", "filename", "mime", "size")} for card in cards]
    payload = {
        "status": "generated", **files[0], "protocol": result.protocol,
        "note": "图片已生成，用户会看到图片卡片；不要说出工具名，也不要编造本机路径。",
    }
    if len(files) > 1:
        payload["images"] = files
    if result.caption:
        payload["provider_caption"] = result.caption
    raw = json.dumps(payload, ensure_ascii=False)
    return ToolResult(raw_data=raw, safe_summary=raw, meta={"validity": "current_turn"})


async def request_image(prompt: str, resolved: dict, *, image_bytes=None, width=None,
                        height=None, char_id=None, batch=False):
    """Shared probe/tool pipeline; retain the bytes-only caller contract by default."""
    req = Request(resolved, image_gen.constrained_prompt(prompt.strip()), image_bytes, width, height)
    result = await generate(req, char_id, make_model_http_client, _TIMEOUT_S)
    return result if batch else result.images[0][0]


def register_tools(registry: dict) -> None:
    def _image_enabled() -> bool:
        return image_gen.tools_enabled()

    def _mutate_image_schema(parameters: dict, char_id: str | None) -> dict | None:
        presets = image_gen.exposed_preset_names(char_id)
        if not presets:
            return None
        parameters.setdefault("properties", {}).setdefault("preset", {})["enum"] = [
            item["name"] for item in presets
        ]
        return parameters

    def _image_loop_context(context):
        from core.prompt_language import text as pt

        note = image_gen.discovery_note(context.get("char_id"))
        result = {
            "discovery_notes": {"media": note} if note else {},
            "presentation_hints": [],
            "observability": {"image_surface": "absent"},
        }
        names = set(context.get("tool_names") or ())
        if "generate_image" not in names or not note:
            return result
        if context.get("is_group") or context.get("is_proactive"):
            return result
        direct = image_gen.looks_like_image_request(context.get("last_user_text"))
        result["observability"]["image_surface"] = "direct" if direct else "discoverable"
        result["presentation_hints"].append(
            pt("本轮已提供 generate_image，可直接调用。用户明确要求画图或改图时使用；只询问能力时说明即可，不自动生图。")
            if direct else pt("当前可用生图：先调用 load_tools_media，再使用返回的 generate_image 定义。")
        )
        result["presentation_hints"].append(note)
        return result

    async def _generate(prompt, preset=None, width=None, height=None, reference_sha256=None, reference_artifact_id=None, use_character_reference=False, *, user_id, char_id):
        try:
            return await generate_image(prompt, preset=preset, width=width, height=height,
                                        reference_sha256=reference_sha256,
                                        reference_artifact_id=reference_artifact_id,
                                        use_character_reference=use_character_reference,
                                        user_id=user_id, char_id=char_id)
        except GenerationError as error:
            unknown = error.error_category in ("timeout", "network") or (error.status_code or 0) >= 500
            message = str(error) + ("；不要重复提交。" if unknown else "")
            return ToolResult(raw_data=message, safe_summary=message, meta={
                "execution_status": "outcome_unknown" if unknown else "failed",
                "validity": "outcome_unknown" if unknown else "execution_failed",
                "failure_code": "image_" + error.error_category, "failure_reason": message,
            })

    async def _pin(sha256, *, user_id, char_id):
        from core.character_image_reference import MAX_UPLOAD_BYTES, save
        from core.chat_media import resolve_chat_media

        from starlette.concurrency import run_in_threadpool

        record = resolve_chat_media(sha256, uid=user_id, char_id=char_id)
        if record.size > MAX_UPLOAD_BYTES:
            raise character_image_reference.ReferenceError("参考图不能超过 10 MB。")
        await run_in_threadpool(save, user_id, char_id, record.path.read_bytes())
        return "已把这张图片固定为当前角色的形象参考图。"

    registry["pin_character_image_reference"] = {
        "func": _pin,
        "description": "根据对话判断用户是否把本轮发来的图片当作你的长期形象参考。如果语义清楚，就主动调用；普通分享、仅供本次改图或用途不明的图片不固定。调用会替换旧参考图，仅在对话支持替换时执行。",
        "category": "media",
        "parameters": {"type": "object", "properties": {
            "sha256": {"type": "string", "description": "本轮用户上传的图片指纹。"},
        }, "required": ["sha256"]},
        "dangerous": False,
        "effect": "write",
        "examples": ["以后画自己就照这个造型", "这是你的新版设定图，以后以这个为准"],
        "keywords": ["固定参考图", "设为参考图"],
        "trace_result": False,
        "echo_event_log": False,
        "loop_direct": True,
        "loop_owner_only": True,
        "requires_image_refs": True,
    }
    registry["generate_image"] = {
        "func": _generate,
        "allow_in_group": False,
        "description": "按提示词生成图片。定义出现后可直接调用；preset 选你想用的图像预设（省略用默认），不要编造本机路径。传 reference_sha256 或 reference_artifact_id 时走图生图（edits），prompt 是改图指令。生成你自己的形象（包括自拍或自画像）时务必勾选 use_character_reference；没有固定图或连接不支持参考图时，说明原因，不能去掉参考图重试。其他主题默认不勾选。",
        "category": "media",
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "画面描述（英文常用），写清主体、氛围、风格。参考图模式时是改图指令（保留什么、改成什么）。"},
                "preset": {"type": "string", "description": "可选：要用的图像预设名；省略用默认预设。"},
                "width": {"type": "integer", "description": "可选：宽度，默认由预设决定。"},
                "height": {"type": "integer", "description": "可选：高度，默认由预设决定。"},
                "use_character_reference": {"type": "boolean", "description": "勾选固定的角色形象参考图。只在 true 时使用；生成自己的形象时务必设为 true。与临时参考图字段互斥。"},
                "reference_sha256": {"type": "string", "description": "可选：参考图 sha256（本轮图片消息或资料库）。与 reference_artifact_id 二选一。"},
                "reference_artifact_id": {"type": "string", "description": "可选：之前生成的图 id。与 reference_sha256 二选一。"},
            },
            "required": ["prompt"],
        },
        "dangerous": False,
        "effect": "write",
        "examples": ["画一张图", "帮我生成图片"],
        "keywords": ["生成图片", "画图", "生成图", "画一张"],
        "trace_args": ["preset"],
        "trace_result": False,
        "echo_event_log": False,
        "image_gen": True,
        "is_enabled": _image_enabled,
        "schema_mutator": _mutate_image_schema,
        "private_receipt": True,
        "receipt_validity_mode": "tool_result",
        "loop_context_provider": _image_loop_context,
    }
