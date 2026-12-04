"""Compatibility checks for the split QQ/IM reply adapter leaf."""
import inspect

import pytest


def test_handler_sync_uses_bootstrap_pipeline_when_facade_not_initialized(monkeypatch):
    import main
    from core.ingress import qq_message_handler as handler

    pipeline = object()
    monkeypatch.setattr(main, "_pipeline", None)
    monkeypatch.setattr(main._bootstrap, "_pipeline", pipeline)
    monkeypatch.setattr(handler, "_pipeline", None)

    main._sync_handler()

    assert main._pipeline is pipeline
    assert handler._pipeline is pipeline


@pytest.mark.asyncio
async def test_main_adapter_facade_keeps_signature_and_late_binds_runtime(monkeypatch):
    import main
    from core.ingress import qq_reality_reply_adapter as leaf

    def public_shape(signature):
        return [(parameter.name, parameter.default) for parameter in signature.parameters.values()]

    assert public_shape(inspect.signature(main._qq_reality_reply_adapter)) == public_shape(
        inspect.signature(leaf._qq_reality_reply_adapter)
    )

    pipeline = object()
    scope = object()
    event_context = object()
    ingress = object()
    calls = []

    async def spy(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(main, "_pipeline", pipeline)
    monkeypatch.setattr(leaf, "_pipeline", None)
    monkeypatch.setattr(leaf, "_qq_reality_reply_adapter", spy)

    await main._qq_reality_reply_adapter(
        ["segment"],
        "user",
        "user content",
        "target",
        False,
        scope,
        pending_paths=["pending-path"],
        event_context=event_context,
        ingress=ingress,
    )

    assert leaf._pipeline is pipeline
    assert calls == [(
        (
            ["segment"], "user", "user content", "target", False, scope,
            ["pending-path"], False, False, False, None, None, None,
            event_context, ingress,
        ),
        {},
    )]
