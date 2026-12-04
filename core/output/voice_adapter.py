"""Voice synthesis compatibility façade."""
import asyncio
import base64
import contextvars
import hashlib
import logging
import re
import time
from pathlib import Path
from typing import Protocol
from weakref import WeakValueDictionary

from core.config_loader import get_config
from core.error_handler import log_error

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).parent.parent.parent

_GSV_PROVIDER = "gsv"
_GSV_DEFAULT_API_URL = "http://127.0.0.1:9880"
_OPENAI_COMPAT_PROVIDER = "openai_compatible"
_PROVIDER_ALIASES = {"gpt_sovits": _GSV_PROVIDER, "gsv": _GSV_PROVIDER}
_DEFAULT_GPT_MODEL = "不训练直接推v3底模！"
_DEFAULT_SOVITS_MODEL = "不训练直接推v2ProPlus底模！"
_GSV_VERSIONS = frozenset({"v2", "v3", "v2Pro", "v2ProPlus"})
_GSV_SYNTHESIS_LOCK = asyncio.Lock()
_GSV_REMOTE_LOCKS = WeakValueDictionary()
_GSV_WORKERS: dict[str, asyncio.Future] = {}
_TTS_REMOTE_PENDING: dict[str, int] = {}
_GSV_CURRENT: dict[str, dict] = {}
# Serialises local TTS ahead of the shared local-model lock; see _hold_local_resource.
_LOCAL_TTS_QUEUE_LOCK = asyncio.Lock()
# True only inside the ``local_resource()`` block in synthesize(), so a provider
# never releases a lock it does not hold.
_HOLDS_LOCAL_RESOURCE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "presence_holds_local_resource", default=False)
_GSV_ACTIVE_MODELS: dict[str, tuple[str, str]] = {}
# Mutable {"held": bool} for the current synthesis; lets the yield helper and the
# outer context agree on whether the shared lock is really owned (cancel-safe).
_LOCAL_RESOURCE_STATE: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "presence_local_resource_state", default=None)
_GSV_DEFAULT_SEGMENT_TIMEOUT = 30.0
_GSV_DEFAULT_MODEL_SWITCH_TIMEOUT = 60.0
_GSV_PROBE_TIMEOUT = 3.0
_TTS_DEFAULT_MAX_PENDING = 4
# Runtime observability (read by /tts-config -> runtime_status).
_TTS_RUNTIME: dict = {
    "pending": 0,
    "dropped": 0,
    "last_error": None,
    "last_error_at": None,
    "unhealthy_urls": {},
}

from core.output.voice.segmentation import (
    _GSV_HARD_BOUNDARIES, _GSV_SOFT_BOUNDARIES,
    _GSV_DEFAULT_SEGMENT_MAX_CHARS, _GSV_DEFAULT_SEGMENT_PAUSE_SECONDS,
    _is_cjk_character, _sanitize_tts_text, _split_sentence_boundaries,
    _split_long_segment, _split_language_runs, split_gsv_segments, _join_pcm_wavs,
)

class TtsBusyError(RuntimeError):
    """Raised when the TTS queue is full; the request is dropped, never parked."""

class GsvTimeoutError(RuntimeError):
    """A GSV call exceeded its hard timeout (the worker thread may still run)."""

from core.output.voice.runtime import get_tts_runtime_status as _runtime_status, record_tts_error as _record_error, probe_gsv_sync as _probe

def get_tts_runtime_status() -> dict:
    return _runtime_status(_TTS_RUNTIME, _TTS_REMOTE_PENDING, _GSV_CURRENT, _GSV_SYNTHESIS_LOCK, _GSV_REMOTE_LOCKS, _GSV_WORKERS, _LOCAL_TTS_QUEUE_LOCK)

def _record_tts_error(error: BaseException, api_url: str | None = None) -> None:
    _record_error(error, api_url, _TTS_RUNTIME, _GSV_ACTIVE_MODELS, GsvTimeoutError)

def _probe_gsv_sync(api_url: str) -> bool:
    return _probe(api_url, _GSV_PROBE_TIMEOUT)

async def _ensure_gsv_healthy(api_url: str) -> None:
    from core.output.voice.errors import ensure_healthy
    await ensure_healthy(api_url, _TTS_RUNTIME, _GSV_ACTIVE_MODELS, _probe_gsv_sync, _GSV_PROBE_TIMEOUT)

async def _run_gsv_call(timeout: float, api_url: str, endpoint: str, lease, func, *args):
    loop = asyncio.get_running_loop()
    worker = loop.run_in_executor(None, func, *args)
    _GSV_WORKERS[endpoint] = worker

    def finish(completed):
        if _GSV_WORKERS.get(endpoint) is completed:
            _GSV_WORKERS.pop(endpoint, None)
        if not completed.cancelled():
            completed.exception()

    worker.add_done_callback(finish)
    try:
        return await asyncio.wait_for(asyncio.shield(worker), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as error:
        state = _LOCAL_RESOURCE_STATE.get()
        if state and state["held"]:
            state["worker"] = worker
        if lease is not None:
            lease.defer_until(worker)
        worker.add_done_callback(lambda _: _GSV_ACTIVE_MODELS.pop(api_url, None))
        if isinstance(error, asyncio.TimeoutError):
            raise GsvTimeoutError(f"GSV call timed out after {timeout:g}s") from error
        raise

def _float_cfg(cfg: dict, key: str, default: float) -> float:
    try:
        value = float(cfg.get(key, default))
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default

class _hold_local_resource:
    """Take the shared local-model lock with explicit ownership tracking.

    Local TTS requests queue on ``_LOCAL_TTS_QUEUE_LOCK`` before the shared lock.
    A speaker hands the shared lock back between sentences while still holding
    ``_GSV_SYNTHESIS_LOCK``; if a second TTS request were waiting on the shared
    lock it would take it and then wait for the GSV lock, deadlocking both
    forever.  With this outer queue, only vision can win the sentence gap.
    """

    async def __aenter__(self):
        from core.video_call import local_resource

        self._lock = local_resource()
        deadline = asyncio.get_running_loop().time() + 110
        try:
            await asyncio.wait_for(_LOCAL_TTS_QUEUE_LOCK.acquire(), 110)
        except asyncio.TimeoutError as error:
            raise TtsBusyError("tts_queue_timeout") from error
        try:
            await asyncio.wait_for(self._lock.acquire(), max(0, deadline - asyncio.get_running_loop().time()))
        except BaseException:
            _LOCAL_TTS_QUEUE_LOCK.release()
            raise
        self._state = {"held": True}
        self._tokens = (_HOLDS_LOCAL_RESOURCE.set(True), _LOCAL_RESOURCE_STATE.set(self._state))
        return self

    async def __aexit__(self, *exc):
        _HOLDS_LOCAL_RESOURCE.reset(self._tokens[0])
        _LOCAL_RESOURCE_STATE.reset(self._tokens[1])
        try:
            if self._state["held"]:
                self._state["held"] = False
                worker = self._state.get("worker")
                if worker is not None and not worker.done():
                    worker.add_done_callback(self._release_after_worker)
                else:
                    self._lock.release()
        finally:
            _LOCAL_TTS_QUEUE_LOCK.release()
        return False

    def _release_after_worker(self, completed):
        worker = self._state.get("worker")
        if worker is not completed and worker is not None and not worker.done():
            worker.add_done_callback(self._release_after_worker)
        else:
            self._lock.release()

async def _yield_shared_local_resource() -> None:
    from core.video_call import local_resource
    state = _LOCAL_RESOURCE_STATE.get()
    if not _HOLDS_LOCAL_RESOURCE.get() or not state or not state["held"]:
        return
    lock = local_resource()
    lock.release()
    state["held"] = False
    await asyncio.sleep(0)
    await asyncio.wait_for(lock.acquire(), 110)
    state["held"] = True

from core.output.voice import gsv_paths as _gsv_paths

def _resolve_audio_path(path: str, *, char_id: str | None = None) -> str:
    _gsv_paths._PROJECT_ROOT = _PROJECT_ROOT
    return _gsv_paths._resolve_audio_path(path, char_id=char_id)

def _resolve_gsv_model_path(path: str, *, char_id: str | None = None, category: str = "gpt_model") -> str:
    _gsv_paths._PROJECT_ROOT = _PROJECT_ROOT
    return _gsv_paths._resolve_gsv_model_path(path, char_id=char_id, category=category)

def _gsv_model_target(cfg: dict, key: str, fallback_key: str, default: str, *, char_id: str | None = None, category: str = "gpt_model") -> str:
    return _resolve_gsv_model_path(str(cfg.get(key) or cfg.get(fallback_key) or default), char_id=char_id, category=category)

from core.output.voice.provider_config import (
    _active_provider_name, get_provider_config, reference_prompt_text, selected_gsv_models,
)

def _char_tts_preset_name(char_id: str) -> str | None:
    """角色卡 presence_ext.tts_preset（角色资产路由：与 presence_ext.model_routing 同构）。

    fail-soft：加载失败/字段缺失 → None（回落全局 tts 配置，与现有单角色部署零迁移）。
    """
    try:
        from core import character_loader
        char = character_loader.load(char_id)
        return (getattr(char, "presence_ext", None) or {}).get("tts_preset") or None
    except Exception:
        return None

def role_tts_preset_name(char_id: str, tts: dict | None = None) -> str | None:
    """An explicit admin route takes precedence over a character-card binding."""
    tts = tts if tts is not None else get_config().get("tts", {})
    routes = tts.get("role_routes") if isinstance(tts.get("role_routes"), dict) else {}
    return routes.get(char_id) or _char_tts_preset_name(char_id)

def role_tts_generated_name(char_id: str) -> str:
    return "role_" + hashlib.sha256(char_id.encode("utf-8")).hexdigest()[:16]

def resolve_tts_config(char_id: str | None = None) -> dict:
    """把 ``tts.presets.<name>`` 命名预设叠加在全局 ``tts:`` 配置之上（角色资产路由）。

    解析顺序：
      1. char_id 为空 → 直接返回全局 tts 配置（未接线的旧调用点行为不变）。
      2. 角色卡未声明 presence_ext.tts_preset → 回落全局配置。
      3. 声明了但 tts.presets 里找不到同名预设 → 记 warning，回落全局配置（fail-soft，
         不能因为一张卡填错预设名就让语音整体哑掉）。
      4. 找到 → 预设字段覆盖全局同名字段（浅合并，预设可以只覆盖部分字段，如只换
         provider/emotions，其余沿用全局默认）。

    只做配置层合并，不改 get_provider_config() / synthesize() 已有的 provider 解析逻辑——
    合并结果原样喂给它们，兼容 legacy 顶层 GSV 字段与 providers 块两种写法。
    """
    base = dict(get_config().get("tts", {}))
    if not char_id:
        return base
    preset_name = role_tts_preset_name(char_id, base)
    if not preset_name:
        return base
    presets = base.get("presets") if isinstance(base.get("presets"), dict) else {}
    preset = presets.get(preset_name)
    if not isinstance(preset, dict):
        logger.warning(
            "[voice_adapter] char_id=%r 声明的 tts_preset=%r 未在 tts.presets 中找到，回落全局 tts 配置",
            char_id, preset_name,
        )
        return base
    merged = dict(base)
    merged.update(preset)
    return merged

from core.output.voice.provider_status import get_provider_status as _provider_status

def get_provider_status(cfg: dict | None = None) -> dict:
    return _provider_status(cfg, voice_resolver=_gsv_voice)

def get_safe_provider_params(cfg: dict | None = None) -> dict:
    """Return editable active-provider settings without ever returning api_key."""
    _provider, selected = get_provider_config(cfg)
    return {key: value for key, value in selected.items() if key != "api_key"}

def _gsv_voice(cfg: dict, emotion: str) -> tuple[str, str, float]:
    emotion_cfg = {}
    if cfg.get("emotion_enabled"):
        emotions = cfg.get("emotions") or {}
        emotion_cfg = emotions.get(emotion) or emotions.get("neutral") or {}
    reference = str(emotion_cfg.get("ref_audio") or "").strip() or str(cfg.get("ref_audio") or "").strip()
    prompt_text = "" if cfg.get("ref_free") else reference_prompt_text(
        cfg, reference, emotion_text=str(emotion_cfg.get("prompt_text") or ""))
    return reference, prompt_text, float(emotion_cfg.get("speed") or cfg.get("speed", 1.0))

class GsvProvider:
    async def synthesize(self, text: str, emotion: str, cfg: dict) -> bytes | None:
        api_url = str(cfg.get("api_url") or _GSV_DEFAULT_API_URL).rstrip("/")
        char_id = str(cfg.get("_presence_char_id") or "") or None
        ref_audio, prompt_txt, speed = _gsv_voice(cfg, emotion)
        if cfg.get("node_url"):
            return await _synthesize_gsv_node(cfg, text, ref_audio, prompt_txt, speed)
        ref_audio = _resolve_audio_path(ref_audio, char_id=char_id)
        if not ref_audio:
            logger.warning("[voice_adapter] GSV ref_audio is not configured")
            return None

        model_pair = selected_gsv_models(cfg)
        if model_pair is None:
            logger.warning("[voice_adapter] selected GSV version lacks a complete model pair")
            return None
        gpt_model = _resolve_gsv_model_path(model_pair[0], char_id=char_id, category="gpt_model")
        sovits_model = _resolve_gsv_model_path(model_pair[1], char_id=char_id, category="sovits_model")
        segments = split_gsv_segments(text, cfg)
        if not segments:
            logger.warning("[voice_adapter] no speakable GSV text remains after sanitization")
            return None
        try:
            pause_seconds = float(cfg.get("segment_pause_seconds", _GSV_DEFAULT_SEGMENT_PAUSE_SECONDS))
        except (TypeError, ValueError):
            pause_seconds = _GSV_DEFAULT_SEGMENT_PAUSE_SECONDS

        def _build_client():
            import os
            from gradio_client import Client, handle_file

            os.environ["no_proxy"] = "localhost,127.0.0.1,::1"
            os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
            client = Client(api_url)
            active_models = _GSV_ACTIVE_MODELS.get(api_url)
            desired_models = (gpt_model, sovits_model)
            if active_models != desired_models:
                # Model selection is global mutable state inside a GSV server.
                # The surrounding async lock keeps a different request from
                # changing weights between this switch and its synthesis call.
                def switch_or_fallback(*, api_name: str, argument: str, desired: str, fallback: str) -> str:
                    try:
                        client.predict(**{argument: desired}, api_name=api_name)
                        return desired
                    except Exception as error:
                        if desired == fallback:
                            raise
                        logger.warning(
                            "[voice_adapter] GSV model switch failed for %s; falling back to base model: %s",
                            argument,
                            error,
                        )
                        client.predict(**{argument: fallback}, api_name=api_name)
                        return fallback

                active_sovits = switch_or_fallback(
                    api_name="/change_sovits_weights",
                    argument="sovits_path",
                    desired=sovits_model,
                    fallback=_DEFAULT_SOVITS_MODEL,
                )
                active_gpt = switch_or_fallback(
                    api_name="/change_gpt_weights",
                    argument="gpt_path",
                    desired=gpt_model,
                    fallback=_DEFAULT_GPT_MODEL,
                )
                _GSV_ACTIVE_MODELS[api_url] = (active_gpt, active_sovits)
            return client

        def _synthesize_segment(client, segment_text: str, segment_language: str) -> bytes:
            from gradio_client import handle_file

            result = client.predict(
                ref_wav_path=handle_file(ref_audio),
                prompt_text=prompt_txt,
                prompt_language=str(cfg.get("prompt_language") or "中文"),
                text=segment_text,
                text_language=segment_language,
                # We have already segmented this request.  Letting GSV cut
                # again reintroduces the v2 sentence-initial word loss.
                how_to_cut="不切",
                top_k=int(cfg.get("top_k", 15)),
                top_p=float(cfg.get("top_p", 1.0)),
                temperature=float(cfg.get("temperature", 1.0)),
                ref_free=bool(cfg.get("ref_free", False)),
                speed=speed,
                if_freeze=bool(cfg.get("if_freeze", False)),
                inp_refs=None,
                sample_steps=int(cfg.get("sample_steps", 8)),
                if_sr=bool(cfg.get("if_sr", False)),
                pause_second=float(cfg.get("pause_second", 0.3)),
                api_name="/get_tts_wav",
            )
            with open(result, "rb") as source:
                return source.read()

        yield_between_segments = (
            bool(cfg.get("yield_shared_resource_between_segments", True))
            and len(segments) >= int(cfg.get("yield_shared_resource_min_segments", 2))
        )
        segment_timeout = _float_cfg(cfg, "segment_timeout_seconds", _GSV_DEFAULT_SEGMENT_TIMEOUT)
        switch_timeout = _float_cfg(cfg, "model_switch_timeout_seconds", _GSV_DEFAULT_MODEL_SWITCH_TIMEOUT)
        from core.inference_resources import origin
        from core.model_network import is_loopback_url

        endpoint = origin(api_url) or api_url
        lock = _GSV_SYNTHESIS_LOCK
        if not is_loopback_url(api_url):
            lock = _GSV_REMOTE_LOCKS.setdefault(endpoint, asyncio.Lock())
        lease = cfg.get("_gpu_lease")
        try:
            await asyncio.wait_for(lock.acquire(), switch_timeout)
            try:
                if endpoint in _GSV_WORKERS:
                    raise TtsBusyError("gsv_worker_draining")
                await _ensure_gsv_healthy(api_url)
                _GSV_CURRENT[endpoint] = {
                    "api_url": origin(api_url), "segments": len(segments), "started_at": time.time()}
                try:
                    client = await _run_gsv_call(switch_timeout, api_url, endpoint, lease, _build_client)
                    wavs: list[bytes] = []
                    for index, (segment_text, segment_language) in enumerate(segments):
                        if index and yield_between_segments:
                            # Hand the shared local-model lock back between sentences so a
                            # video-call frame can slip into the gap instead of starving.
                            await _yield_shared_local_resource()
                        wavs.append(await _run_gsv_call(
                            segment_timeout, api_url, endpoint, lease, _synthesize_segment, client, segment_text, segment_language))
                finally:
                    _GSV_CURRENT.pop(endpoint, None)
            finally:
                lock.release()
            joined = _join_pcm_wavs(wavs, pause_seconds)
            if joined is None:
                raise RuntimeError("GSV returned incompatible WAV segments")
            return joined
        except BaseException as error:
            _record_tts_error(error, api_url)
            raise

from core.output.voice.gsv_node_provider import _synthesize_gsv_node

from core.output.voice.openai_compatible import OpenAICompatibleProvider

class TtsProvider(Protocol):
    async def synthesize(self, text: str, emotion: str, cfg: dict) -> bytes | None: ...

_PROVIDERS: dict[str, TtsProvider] = {
    _GSV_PROVIDER: GsvProvider(),
    _OPENAI_COMPAT_PROVIDER: OpenAICompatibleProvider(),
}

from core.output.voice.text import clean_tts_text

async def synthesize(text: str, emotion: str = "neutral", *, char_id: str | None = None,
                     raise_node_error: bool = False) -> bytes | None:
    """
    将文本合成为语音，返回 wav 音频二进制数据。

    配置项（config.yaml tts 节）：
        api_url      — GPT-SoVITS API 地址，默认 http://127.0.0.1:9880
        ref_audio    — 参考音频本地路径（必填，留空时跳过合成）
        prompt_text  — 参考音频对应文字（可留空）
        speed        — 语速倍率，1.0 为正常

    char_id：给定时按该角色卡 presence_ext.tts_preset 解析命名预设（角色资产路由，
    见 resolve_tts_config()）；省略时用全局 tts 配置（未接线调用点的现状行为）。

    成功返回 bytes，失败返回 None（已记录详细日志）。
    超时：GSV 每段默认 30s、模型切换默认 60s（segment_timeout_seconds /
    model_switch_timeout_seconds）；等待队列上限 max_pending（默认 4），满则丢弃。
    """
    text = clean_tts_text(text)
    provider, provider_cfg = get_provider_config(resolve_tts_config(char_id))
    if char_id:
        provider_cfg = dict(provider_cfg)
        provider_cfg["_presence_char_id"] = char_id
    started_at = time.perf_counter()
    if not text:
        from core.api_call_log import append
        append(caller="tts", purpose="synthesize", provider=provider, model="", duration_ms=0, ok=False, output_hint="empty_text")
        logger.warning("[voice_adapter] text is empty after TTS sanitization")
        return None
    adapter = _PROVIDERS.get(provider)
    if adapter is None:
        from core.api_call_log import append
        append(caller="tts", purpose="synthesize", provider=provider, model="", duration_ms=int((time.perf_counter() - started_at) * 1000), ok=False, output_hint="unsupported_provider")
        logger.warning("[voice_adapter] unsupported provider=%s", provider)
        return None
    try:
        max_pending = int(provider_cfg.get("max_pending", _TTS_DEFAULT_MAX_PENDING))
    except (TypeError, ValueError):
        max_pending = _TTS_DEFAULT_MAX_PENDING
    from core.inference_resources import GpuResourceBusy, origin, reserve
    from core.model_network import is_loopback_url

    if provider == _GSV_PROVIDER:
        endpoint = str(provider_cfg.get("node_url") or provider_cfg.get("api_url") or _GSV_DEFAULT_API_URL)
    else:
        endpoint = str(provider_cfg.get("base_url") or "")
    local_tts = is_loopback_url(endpoint)
    remote = origin(endpoint) if not local_tts else ""
    pending = _TTS_REMOTE_PENDING if remote else _TTS_RUNTIME
    pending_key = remote or "pending"
    if pending.get(pending_key, 0) >= max(1, max_pending):
        from core.api_call_log import append
        _TTS_RUNTIME["dropped"] += 1
        append(caller="tts", purpose="synthesize", provider=provider, model="", duration_ms=0, ok=False, output_hint="queue_full")
        logger.warning("[voice_adapter] TTS queue full (%d pending); request dropped", pending[pending_key])
        return None
    pending[pending_key] = pending.get(pending_key, 0) + 1
    try:
        async def call(slot):
            if provider == _GSV_PROVIDER and not provider_cfg.get("node_url"):
                return await adapter.synthesize(text, emotion, {**provider_cfg, "_gpu_lease": slot})
            state = _LOCAL_RESOURCE_STATE.get()

            def hold_worker(worker):
                state["worker"] = worker

            async def speak():
                from core.output.gsv_node import GsvNodeError, wait_for_recovery
                try:
                    return await adapter.synthesize(text, emotion, provider_cfg)
                except GsvNodeError as error:
                    if error.code == "node_timeout" and (slot.group or state):
                        recovery = asyncio.create_task(wait_for_recovery(endpoint, provider_cfg["api_key"]))
                        slot.defer_until(recovery)
                        if state:
                            hold_worker(recovery)
                    raise

            return await slot.run(speak(), on_cancel=hold_worker if state else None)

        if local_tts:
            async with _hold_local_resource():
                with reserve(endpoint) as slot:
                    audio_bytes = await call(slot)
        else:
            with reserve(endpoint) as slot:
                audio_bytes = await call(slot)
        from core.api_call_log import append
        append(caller="tts", purpose="synthesize", provider=provider, model="", duration_ms=int((time.perf_counter() - started_at) * 1000), ok=bool(audio_bytes), output_hint=f"{len(audio_bytes)}_bytes" if audio_bytes else "empty_audio")
        if audio_bytes:
            logger.info("[voice_adapter] provider=%s synthesized %d bytes", provider, len(audio_bytes))
            return audio_bytes
        return None
    except Exception as e:
        from core.api_call_log import append
        from core.output.gsv_node import GsvNodeError
        reason = e.code if isinstance(e, GsvNodeError) else str(e) if isinstance(e, (GpuResourceBusy, TtsBusyError)) else type(e).__name__
        append(caller="tts", purpose="synthesize", provider=provider, model="", duration_ms=int((time.perf_counter() - started_at) * 1000), ok=False, output_hint=reason)
        if isinstance(e, GsvNodeError):
            _record_tts_error(e)
            logger.warning("[voice_adapter] private GSV node failed: %s", reason)
            if raise_node_error:
                raise
        else:
            log_error("voice_adapter.synthesize", e)
        return None
    finally:
        pending[pending_key] -= 1
        if remote and pending[pending_key] == 0:
            pending.pop(pending_key, None)

from core.output.voice.delivery import send_voice

# ── 类封装 ─────────────────────────────────────────────────────────────────────

class VoiceAdapter:
    """VoiceAdapter 类封装，代理到模块级函数"""

    async def synthesize(self, text: str, emotion: str = "neutral") -> bytes | None:
        return await synthesize(text, emotion)

    async def send_voice(self, target_id: str, audio_bytes: bytes, is_group: bool = False):
        await send_voice(target_id, audio_bytes, is_group)
