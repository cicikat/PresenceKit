"""
tests/test_run_llm_retry.py — EIR-1.0 / E0-02

新语义（取代旧 with_retry 降级语义）：

  - ReplyGeneration.run_llm() 直接调用 llm_client.chat()；LLM 重试、主备
    切换与协议恢复的唯一所有者是 llm_failover.execute_create()。
  - chat() 失败时异常原样向调用边界传播：不返回角色口吻 fallback、
    不返回空字符串、不在 run_llm 层再起一轮重试。
  - context_continuity.acknowledge() 只在真实模型响应成功后调用恰好 1 次；
    失败/取消时调用 0 次。
  - CancelledError 保留取消语义，不被转成普通错误回复。
  - require_complete=True 与普通路径失败语义一致。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from tests.fixtures.public_assets import TEST_CHAR_ID
from unittest.mock import AsyncMock

import pytest


@dataclass
class _MockCharacter:
    name: str = "Companion"


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    import core.config_loader as config_loader

    fixed_config = {"anti_collapse": {"prefix_retry": False}}
    monkeypatch.setattr(config_loader, "get_config", lambda: fixed_config)


@pytest.fixture
def _ack(monkeypatch):
    calls: list = []
    import core.context_continuity as continuity

    monkeypatch.setattr(continuity, "acknowledge", lambda messages: calls.append(messages))
    return calls


def _make_pipeline():
    from core.pipeline import Pipeline

    return Pipeline(_MockCharacter(), lore_engine=None, active_character_id=TEST_CHAR_ID)


@pytest.mark.asyncio
async def test_llm_success_returns_real_response_and_acknowledges_once(monkeypatch, sandbox, _ack):
    import core.llm_client as llm_client

    monkeypatch.setattr(llm_client, "chat", AsyncMock(return_value="回复文本"))
    pipeline = _make_pipeline()
    reply = await pipeline.generation.run_llm([{"role": "user", "content": "hi"}])
    assert reply == "回复文本"
    assert len(_ack) == 1


@pytest.mark.asyncio
async def test_llm_failure_propagates_without_fallback_or_second_retry(monkeypatch, sandbox, _ack):
    """失败原样传播；chat 只被调用 1 次（run_llm 不再叠加重试）；不 acknowledge。"""
    import core.llm_client as llm_client

    calls = 0

    async def always_fail(messages, **kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("provider down")

    monkeypatch.setattr(llm_client, "chat", always_fail)
    pipeline = _make_pipeline()
    from core.errors import PresenceKitError
    with pytest.raises(PresenceKitError) as excinfo:
        await pipeline.generation.run_llm([{"role": "user", "content": "hi"}])
    # Raw provider errors are normalized, not guessed: RuntimeError has no
    # recognizable transport/status signature, so it lands in internal.
    assert excinfo.value.code == "internal.unexpected"
    assert isinstance(excinfo.value.__cause__, RuntimeError)
    assert calls == 1
    assert _ack == []


@pytest.mark.asyncio
async def test_llm_failure_does_not_mutate_messages(monkeypatch, sandbox, _ack):
    import core.llm_client as llm_client

    monkeypatch.setattr(llm_client, "chat", AsyncMock(side_effect=RuntimeError("boom")))
    pipeline = _make_pipeline()
    original = [{"role": "user", "content": "hi"}]
    from core.errors import PresenceKitError
    with pytest.raises(PresenceKitError):
        await pipeline.generation.run_llm(original)
    assert original == [{"role": "user", "content": "hi"}]


@pytest.mark.asyncio
async def test_cancellation_is_not_converted_to_error_reply(monkeypatch, sandbox, _ack):
    import core.llm_client as llm_client

    async def cancelled(messages, **kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(llm_client, "chat", cancelled)
    pipeline = _make_pipeline()
    with pytest.raises(asyncio.CancelledError):
        await pipeline.generation.run_llm([{"role": "user", "content": "hi"}])
    assert _ack == []


@pytest.mark.asyncio
async def test_require_complete_failure_semantics_match_normal_path(monkeypatch, sandbox, _ack):
    import core.llm_client as llm_client

    monkeypatch.setattr(llm_client, "chat", AsyncMock(side_effect=RuntimeError("boom")))
    pipeline = _make_pipeline()
    from core.errors import PresenceKitError
    with pytest.raises(PresenceKitError):
        await pipeline.generation.run_llm(
            [{"role": "user", "content": "hi"}], require_complete=True)
    assert _ack == []
