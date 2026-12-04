"""Runtime error bookkeeping and timed health recovery for speech gateways."""
import asyncio
import time


def record_tts_error(error, api_url, runtime, active_models, timeout_error_type):
    runtime["last_error"] = f"{type(error).__name__}: {str(error)[:200]}"
    runtime["last_error_at"] = time.time()
    if api_url:
        active_models.pop(api_url, None)
        if isinstance(error, timeout_error_type):
            runtime["unhealthy_urls"][api_url] = time.time()


async def ensure_healthy(api_url, runtime, active_models, probe, probe_timeout):
    if api_url not in runtime["unhealthy_urls"]:
        return
    loop = asyncio.get_running_loop()
    try:
        ok = await asyncio.wait_for(
            loop.run_in_executor(None, probe, api_url), probe_timeout + 1)
    except asyncio.TimeoutError:
        ok = False
    if not ok:
        raise RuntimeError("GSV is unhealthy (probe failed); request skipped")
    runtime["unhealthy_urls"].pop(api_url, None)
    active_models.pop(api_url, None)
