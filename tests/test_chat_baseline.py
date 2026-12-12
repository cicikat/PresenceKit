"""A retry is an attempt. Unknown billing must not look like a zero-token success."""
from core import api_call_log, chat_timing
from scripts.chat_baseline import summarize


def test_turn_attempts_coverage_and_isolation(sandbox, caplog):
    import time
    with caplog.at_level("INFO", logger="core.chat_timing"):
        for idx, inputs in enumerate(((10, 20), (40, None), (0,))):
            token = chat_timing.begin(time.monotonic())
            try:
                for i, count in enumerate(inputs):
                    assert api_call_log.append(
                        caller="fixture", purpose="chat", provider="stub", model="local",
                        duration_ms=20, ok=count is not None, logical_call_id="same",
                        attempt_id=str(i), prompt_cache={"input_tokens": count,
                                                       "cached_input_tokens": 0 if count == 0 else 5})
                assert api_call_log.append(
                    caller="fixture", purpose="chat", provider="stub", model="local",
                    duration_ms=0, ok=False, logical_call_id="same", skip_reason="breaker_open")
            finally:
                chat_timing.finish(token, "mobile", "failed" if idx == 2 else "complete", None, None)
    report = summarize(caplog.messages)
    good = report["mobile/ok"]
    assert (good["attempts"], good["measured"], good["known_input_tokens"]) == (4, 3, 70)
    assert good["cache_ratio"] == 15 / 70
    assert good["input_tokens"] == {"n": 1, "p50": 30, "p95": 30}
    assert "first_push_ms" not in good
    assert report["mobile/failed"]["known_input_tokens"] == 0
