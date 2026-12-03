"""Private GSV node request projection."""
import asyncio
from core.output.voice.provider_config import selected_gsv_models
from core.output.voice.segmentation import split_gsv_segments
_GSV_DEFAULT_SEGMENT_PAUSE_SECONDS = 0.25
_GSV_DEFAULT_SEGMENT_TIMEOUT = 30.0
_GSV_DEFAULT_MODEL_SWITCH_TIMEOUT = 60.0

def _float_cfg(cfg: dict, key: str, default: float) -> float:
    try:
        value = float(cfg.get(key, default))
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default

async def _synthesize_gsv_node(cfg: dict, text: str, reference: str, prompt_text: str, speed: float) -> bytes:
    from core.output import gsv_node
    from pydantic import ValidationError

    gsv_node.validate_options(cfg, prompt_text)
    ids = gsv_node.resource_ids(cfg, reference, selected_gsv_models(cfg))
    languages = {"中文": "all_zh", "英文": "en", "日文": "all_ja", "韩文": "all_ko", "粤语": "all_yue",
                 "中英混合": "zh", "日英混合": "ja", "韩英混合": "ko", "粤英混合": "yue",
                 "多语种混合": "auto", "多语种混合(粤语)": "auto_yue"}
    prompt_lang = str(cfg.get("prompt_language") or "中文")
    try:
        speech = gsv_node.SpeechRequest(
            **ids, prompt_text=prompt_text, prompt_lang=languages.get(prompt_lang, prompt_lang),
            speed=speed, segments=[(part, languages[language]) for part, language in split_gsv_segments(text, cfg)],
            pause_seconds=cfg.get("segment_pause_seconds", _GSV_DEFAULT_SEGMENT_PAUSE_SECONDS),
            segment_timeout=_float_cfg(cfg, "segment_timeout_seconds", _GSV_DEFAULT_SEGMENT_TIMEOUT),
            switch_timeout=_float_cfg(cfg, "model_switch_timeout_seconds", _GSV_DEFAULT_MODEL_SWITCH_TIMEOUT),
            top_k=cfg.get("top_k", 15), top_p=cfg.get("top_p", 1.0), temperature=cfg.get("temperature", 1.0),
            sample_steps=cfg.get("sample_steps", 8), super_sampling=bool(cfg.get("if_sr")),
            fragment_interval=cfg.get("pause_second", 0.3),
        )
    except ValidationError:
        raise gsv_node.GsvNodeError("node_config_invalid") from None
    return await gsv_node.synthesize(str(cfg["node_url"]), str(cfg.get("api_key") or ""), speech)
