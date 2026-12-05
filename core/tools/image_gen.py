"""generate_image tool: OpenAI-compatible image generation, artifacts delivery."""
from __future__ import annotations

import base64
import json
import logging
import time

import httpx

from core import image_gen, api_call_log, character_image_reference
from core.model_network import make_model_http_client
from core.tools.chat_artifacts import ArtifactError, store_generated_image
from core.tools.tool_result import ToolResult

logger = logging.getLogger(__name__)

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
    raw = await request_image(prompt, resolved, image_bytes=image_bytes, width=width, height=height)
    stored = store_generated_image(raw, ext=".png", user_id=user_id, char_id=char_id)
    raw = json.dumps({
            "status": "generated",
            "id": stored["id"],
            "filename": stored["filename"],
            "mime": stored["mime"],
            "size": stored["size"],
            "note": "图片已生成，用户会看到图片卡片；不要说出工具名，也不要编造本机路径。",
        }, ensure_ascii=False)
    return ToolResult(
        raw_data=raw,
        safe_summary=raw,
        meta={"validity": "current_turn"},
    )


async def request_image(prompt: str, resolved: dict, *, image_bytes=None, width=None, height=None) -> bytes:
    """Shared production/probe request; never stores an artifact or touches chat state."""
    prompt = image_gen.constrained_prompt(prompt.strip())
    if resolved.get("provider_kind") == "venice":
        from core.venice_images import request_image as venice_request
        return await venice_request(prompt, resolved, image_bytes=image_bytes, width=width, height=height)
    if resolved.get("provider_kind") == "runware":
        from core.runware_images import request_image as runware_request
        return await runware_request(prompt, resolved, image_bytes=image_bytes, width=width, height=height)
    if image_bytes is not None:
        url = resolved["base_url"].rstrip("/") + "/images/edits"
        headers = {"User-Agent": "PresenceKit/1.0"}
        if resolved["api_key"]:
            headers["Authorization"] = f"Bearer {resolved['api_key']}"
        started = time.perf_counter()
        client = make_model_http_client(None, httpx.Timeout(timeout=_TIMEOUT_S, connect=10.0))
        try:
            ref_data, ref_mime, _src = image_bytes
            ext = ref_mime.split("/")[-1].replace("jpeg", "jpg")
            response = await client.post(
                url,
                headers=headers,
                files={"image": (f"reference.{ext}", ref_data, ref_mime)},
                data={"model": resolved["model"], "prompt": prompt.strip(), "n": "1", "response_format": "b64_json"},
            )
            response.raise_for_status()
        except Exception as exc:
            _log_failure(resolved, started, exc)
            raise _media_error(exc, resolved) from exc
        finally:
            try:
                await client.aclose()
            except Exception:
                pass
    else:
        body: dict = {
            "model": resolved["model"],
            "prompt": prompt.strip(),
            "n": 1,
            "response_format": "b64_json",
        }
        extra = resolved.get("extra_params") or {}
        body.update(extra)
        body["prompt"] = prompt
        if width or height:
            body.setdefault("size", f"{int(width) if width else 1024}x{int(height) if height else 1024}")
        url = resolved["base_url"].rstrip("/") + "/images/generations"
        headers = {"Content-Type": "application/json", "User-Agent": "PresenceKit/1.0"}
        if resolved["api_key"]:
            headers["Authorization"] = f"Bearer {resolved['api_key']}"
        started = time.perf_counter()
        client = make_model_http_client(None, httpx.Timeout(timeout=_TIMEOUT_S, connect=10.0))
        try:
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
        except Exception as exc:
            _log_failure(resolved, started, exc)
            raise _media_error(exc, resolved) from exc
        finally:
            try:
                await client.aclose()
            except Exception:
                pass
    try:
        payload = response.json()
    except Exception as exc:
        api_call_log.append(
            caller="image_gen",
            purpose="generate_image",
            provider=resolved["provider_kind"],
            model=resolved["model"],
            duration_ms=int((time.perf_counter() - started) * 1000),
            ok=False,
            output_hint="",
            protocol="images_generations",
            error_category="protocol_incompatible",
        )
        raise ValueError("生成图返回的不是有效 JSON。") from exc
    data = (payload.get("data") or [{}])[0] if isinstance(payload, dict) else {}
    b64 = data.get("b64_json") if isinstance(data, dict) else None
    if not b64:
        api_call_log.append(
            caller="image_gen",
            purpose="generate_image",
            provider=resolved["provider_kind"],
            model=resolved["model"],
            duration_ms=int((time.perf_counter() - started) * 1000),
            ok=False,
            output_hint="",
            protocol="images_generations",
            error_category="protocol_incompatible",
        )
        raise ValueError("生成图返回缺少图片数据。")
    try:
        raw = base64.b64decode(str(b64), validate=True)
    except Exception as exc:
        api_call_log.append(
            caller="image_gen",
            purpose="generate_image",
            provider=resolved["provider_kind"],
            model=resolved["model"],
            duration_ms=int((time.perf_counter() - started) * 1000),
            ok=False,
            output_hint="",
            protocol="images_generations",
            error_category="protocol_incompatible",
        )
        raise ValueError("生成图返回的数据不是有效 base64。") from exc
    if len(raw) > image_gen.MAX_IMAGE_BYTES:
        raise ValueError("生成的图片超过 25MB 上限。")
    api_call_log.append(
        caller="image_gen",
        purpose="generate_image",
        provider=resolved["provider_kind"],
        model=resolved["model"],
        duration_ms=int((time.perf_counter() - started) * 1000),
        ok=True,
        output_hint=f"{len(raw)} bytes",
        protocol="images_generations",
    )
    return raw


def _log_failure(resolved: dict, started: float, exc: BaseException) -> None:
    status = getattr(exc, "response", None)
    error_category = image_gen_httpx_error_category(exc)
    api_call_log.append(
        caller="image_gen",
        purpose="generate_image",
        provider=resolved["provider_kind"],
        model=resolved["model"],
        duration_ms=int((time.perf_counter() - started) * 1000),
        ok=False,
        output_hint="",
        protocol="images_generations",
        error_category=error_category,
    )


def _media_error(exc: BaseException, resolved: dict) -> ValueError:
    """Wrap a provider failure, carrying the unified media code (E1-04).

    The user-facing text keeps the existing shape; the structured info
    rides along so callers/audit can distinguish auth / quota / timeout /
    parse failures without reading the provider's raw body.
    """
    from core.errors.faults import classify_media_error

    err = ValueError(
        f"生成图失败（预设 {resolved['name']}，{image_gen_httpx_error_category(exc)}）。"
    )
    err.error_info = classify_media_error(  # type: ignore[attr-defined]
        exc, operation="image.generate",
        provider=str(resolved.get("provider_kind") or ""),
        model=str(resolved.get("model") or ""),
    )
    return err


def image_gen_httpx_error_category(exc: BaseException) -> str:
    from core.llm_protocol import error_category_for_exception

    return error_category_for_exception(exc) if not isinstance(exc, (TimeoutError,)) else "timeout"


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
        return await generate_image(prompt, preset=preset, width=width, height=height,
                                    reference_sha256=reference_sha256,
                                    reference_artifact_id=reference_artifact_id,
                                    use_character_reference=use_character_reference,
                                    user_id=user_id, char_id=char_id)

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
