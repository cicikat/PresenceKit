from __future__ import annotations


def test_llm_client_facade_reexports_split_implementations_and_preserves_globals():
    from core import llm_client
    from core import llm_execution, llm_probe, llm_telemetry, llm_transport

    assert llm_client._record_api_call.__code__ is llm_telemetry._record_api_call.__code__
    assert llm_client._get_vision_client.__code__ is llm_transport._get_vision_client.__code__
    assert llm_client.chat.__wrapped__.__code__ is llm_execution.chat.__code__
    assert llm_client.chat.__wrapped__.__globals__ is llm_client.__dict__
    assert llm_client.chat_turn.__wrapped__.__globals__ is llm_client.__dict__
    assert llm_client.chat_stream.__wrapped__.__globals__ is llm_client.__dict__
    assert llm_client.parse_probe_response.__code__ is llm_probe.parse_probe_response.__code__
    assert llm_client._get_vision_client.__globals__ is llm_client.__dict__


def test_llm_protocol_facade_reexports_protocol_family_implementations():
    from core import llm_protocol
    from core import llm_protocol_anthropic, llm_protocol_chat, llm_protocol_responses

    assert llm_protocol._normalize_chat_completion.__code__ is llm_protocol_chat._normalize_chat_completion.__code__
    assert llm_protocol._normalize_responses.__code__ is llm_protocol_responses._normalize_responses.__code__
    assert llm_protocol._normalize_anthropic_messages.__code__ is llm_protocol_anthropic._normalize_anthropic_messages.__code__
    assert llm_protocol._normalize_chat_completion.__globals__ is llm_protocol.__dict__
    assert llm_protocol.create.__module__ == llm_protocol.__name__
    assert llm_protocol.portable_tool_spec.__module__ == llm_protocol.__name__
    assert llm_protocol.coerce_tool_args.__module__ == llm_protocol.__name__
    assert llm_protocol.canonical_tool_history.__module__ == llm_protocol.__name__


def test_llm_failover_facade_keeps_runner_patches_and_single_breaker_ledger():
    from core import llm_breaker, llm_failover, llm_failover_runner

    assert llm_failover.execute_create.__code__ is llm_failover_runner.execute_create.__code__
    assert llm_failover.breaker_record.__code__ is llm_breaker.breaker_record.__code__
    assert llm_failover.execute_create.__globals__ is llm_failover.__dict__
    assert llm_failover.breaker_record.__globals__ is llm_failover.__dict__
    assert llm_failover._BREAKERS is llm_breaker._BREAKERS
    assert llm_failover.UpstreamQuotaExhausted is llm_breaker.UpstreamQuotaExhausted
