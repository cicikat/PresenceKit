"""Runtime observations and GSV health/error bookkeeping."""
import asyncio
from core.output.voice.errors import record_tts_error as _record_error
def get_tts_runtime_status(runtime, remote_pending, current_map, synthesis_lock, remote_locks, workers, queue_lock) -> dict:
    """Read-only snapshot: lock holder, queue length, last error, GSV health."""
    from core.video_call import local_resource

    current = next(iter(current_map.values()), None)
    return {
        "pending": runtime["pending"] + sum(remote_pending.values()),
        "dropped": runtime["dropped"],
        "current": dict(current) if current else None,
        "local_resource_locked": local_resource().locked(),
        "gsv_lock_locked": synthesis_lock.locked() or any(lock.locked() for lock in list(remote_locks.values())),
        "gsv_workers_pending": len(workers),
        "gsv_active_requests": len(current_map),
        "tts_queue_locked": queue_lock.locked(),
        "last_error": runtime["last_error"],
        "last_error_at": runtime["last_error_at"],
        "healthy": not runtime["unhealthy_urls"],
        "unhealthy_urls": dict(runtime["unhealthy_urls"]),
    }



def record_tts_error(error, api_url, runtime, active_models, timeout_type):
    from core.output.voice.errors import record_tts_error
    record_tts_error(error, api_url, runtime, active_models, timeout_type)



def probe_gsv_sync(api_url: str, probe_timeout: float) -> bool:
    import urllib.request

    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        opener.open(api_url, timeout=probe_timeout).close()
        return True
    except Exception as error:  # HTTP error pages still prove the server is alive
        return getattr(error, "code", None) is not None
