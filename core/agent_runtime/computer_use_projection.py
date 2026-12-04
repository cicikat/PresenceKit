"""Configuration and status projections for Computer Use."""
from __future__ import annotations
from core import config_loader
from core.agent_runtime.computer_use_vision import _vision_projection
CAPABILITY = "computer_use"
VISION_TIMEOUT_DEFAULTS = {"local": 18, "cloud": 25}

def enabled(config: dict | None = None) -> bool:
    config = (config_loader.get_config() or {}) if config is None else config
    block = config.get("computer_use")
    return isinstance(block, dict) and block.get("enabled") is True

def vision_timeouts(config: dict | None = None) -> dict[str, int]:
    config = config_loader.get_config() if config is None else config
    block = (config or {}).get("computer_use")
    block = block if isinstance(block, dict) else {}
    timeouts = {}
    for mode, default in VISION_TIMEOUT_DEFAULTS.items():
        key = f"{mode}_vision_timeout_s"
        value = block.get(key)
        timeouts[key] = value if type(value) is int and 1 <= value <= default else default
    return timeouts

def snapshot(config: dict | None = None, *, device=None, run=None, last=None) -> dict:
    from core.image_presets import snapshot as image_snapshot

    config = (config_loader.get_config() or {}) if config is None else config
    route = next(row for row in image_snapshot(config)["purposes"] if row["purpose"] == CAPABILITY)
    current = (last or {}).copy()
    if run is not None:
        current = {
            "task_id": run.lease.task_id, "state": "paused" if run.device.state == "paused" else "running",
            "steps": run.steps, "actions": run.actions,
            "average_step_ms": round(run.total_ms / run.steps) if run.steps else 0, "last_error": None,
            "last_vision": run.last_vision,
        }
    vision_state = route["blocking_reason"]
    if device is not None:
        _, vision_state = _vision_projection(device)
        vision_state = vision_state or ("paused" if device.state == "paused" else "")
    elif route["transport_mode"] == "cloud_proxy":
        vision_state = "cloud_vision_not_authorized"
    return {"enabled": enabled(config), "device_online": device is not None,
            "scope": device.scope if device else None,
            "model_route": route["connection"], "vision_ready": route["ready"],
            "transport_mode": route["transport_mode"], "vision_state": vision_state,
            **vision_timeouts(config), **current}
