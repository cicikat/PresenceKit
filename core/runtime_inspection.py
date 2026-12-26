"""Bounded, read-only projections for the character. No raw config or logs."""
import datetime as dt
import json
import platform
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from core import image_presets, model_registry, silent_failure
from core.deployment_capabilities import deployment_mode
from core.safe_write import safe_write_json
from core.sandbox import get_paths
from core.sensitive_redaction import redact_for_export


def _timestamp():
    return dt.datetime.fromtimestamp(silent_failure.process_started_at(), dt.timezone.utc).isoformat()


def _starts_path():
    return get_paths().runtime_warning_log().with_name("service_starts.json")


def _starts():
    try:
        rows = json.loads(_starts_path().read_text(encoding="utf-8"))
        return [dt.datetime.fromisoformat(row).isoformat() for row in rows][-32:]
    except (OSError, ValueError, TypeError):
        return []


def record_start():
    starts = _starts()
    current = _timestamp()
    if current not in starts:
        return safe_write_json(_starts_path(), (starts + [current])[-32:], keep_bak=False)
    return True


def _label(value):
    return redact_for_export(str(value or ""))[:100]


def _endpoint(preset):
    try:
        url = urlsplit(str(preset.get("base_url") or ""))
        if url.scheme in {"http", "https"} and url.hostname:
            return _label(url.hostname) + (f":{url.port}" if url.port else "")
    except ValueError:
        pass
    return None


def _model(category, char_id, detailed):
    try:
        info = model_registry.resolve_category_info(category, char_id=char_id)
        mp = model_registry._get_preset_config()
    except (KeyError, ValueError):
        return None
    preset = mp.get("presets", {}).get(info["effective_preset"], {})
    view = {key: _label(info[key]) for key in ("model", "effective_preset", "provider_kind")}
    if detailed:
        params = model_registry.resolve_params(mp.get("defaults", {}), preset.get("params", {}),
                                               info["provider_kind"])
        view.update(server=_endpoint(preset), fallback=_label(info["fallback_preset"]),
                    protocol=_label(info["api_protocol"]), image_input=_label(info["image_input"]),
                    params={k: v for k, v in params.items() if type(v) in (int, float)})
    return view


def _vision(purpose):
    try:
        route = image_presets.resolve_purpose(purpose)
    except KeyError:
        return None
    preset = route["config"]
    return dict(kind=_label(route["kind"]), model=_label(preset.get("model")),
                server=_endpoint(preset), ready=route["ready"], preset=_label(route["name"]))


def _commits():
    root = Path(__file__).resolve().parents[1]
    if not (root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", "--no-pager", "log", "--no-show-signature", "-6", "--no-merges",
             "--format=%h %cs %s", "--"], cwd=root, timeout=2, check=True,
            capture_output=True, encoding="utf-8", errors="replace",
        )
        return [_label(line) for line in result.stdout.splitlines()[:6]]
    except (OSError, subprocess.SubprocessError):
        return None


def _turn_chat(char_id):
    from core.llm_turn_route import current_route
    turn = current_route()
    if not turn:
        return None
    entry = turn.routes.get(("chat", char_id, None))
    if not entry:
        return None
    fallback = turn.category == "chat" and turn.char_id == char_id and turn.effective is not None
    client = turn.effective if fallback else entry[0]
    return {"model": _label(client.model), "preset": _label(client.name),
            "role": "fallback" if fallback else "primary"}


def inspect_runtime(char_id, section, offset=0):
    if section == "changes":
        return {"commits": _commits(), "note": "本机代码库最近提交摘要，仅供参考。空缺表示无可用版本记录，不能据此认定已加载。"}
    if section == "starts":
        return {"started_at": _timestamp(), "service_starts": _starts(),
                "note": "仅记录功能启用后的后端进程启动，最多32次，无法判断重启原因。"}
    if section == "vision":
        purposes = image_presets.PURPOSES
        return {"more": len(purposes) > offset + 4,
                "auxiliary": {key: _vision(key) for key in purposes[offset:offset+4]}}
    if section == "models":
        mp = model_registry.get_config().get("model_presets", {})
        profile = model_registry.resolve_category_info("chat", char_id=char_id)["effective_profile"] if mp else ""
        profiles = mp.get("routing_profiles", {})
        routes = profiles.get(profile) or next(iter(profiles.values()), {})
        categories = list(dict.fromkeys(["chat", "summary", "probe", *routes]))
        return {"more": len(categories) > offset + 2, "profile": _label(profile), "configured_routes": {
            _label(key): _model(key, char_id, True) for key in categories[offset:offset+2]}}
    return {"turn_chat": _turn_chat(char_id), "chat": _model("chat", char_id, False), "auxiliary_vision": _vision("chat_upload"),
            "started_at": _timestamp(), "deployment": deployment_mode(), "os": platform.system(),
            "note": "chat 是本角色主对话配置。辅助视觉只处理图片，不代表你的身份。turn_chat 为本轮绑定路由，缺失时勿推断实际调用。按需再查 models、vision、starts、changes。"}
