"""LLM chat, tool-turn and streaming execution."""
from __future__ import annotations
from dataclasses import dataclass


def _first_chat_choice(
    response: Any,
    *,
    operation: str,
    require_tool_fields: bool = False,
    require_serializable_message: bool = False,
):
    """Validate the minimum response contract before any `.choices` access."""
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise UpstreamResponseFormatError(
            f"{operation} received {type(response).__name__}, expected an OpenAI "
            "ChatCompletion with choices[0].message"
        )

    choice = choices[0]
    message = getattr(choice, "message", None)
    if message is None or not hasattr(message, "content"):
        raise UpstreamResponseFormatError(
            f"{operation} response is missing choices[0].message.content"
        )
    if require_tool_fields and (
        not hasattr(choice, "finish_reason") or not hasattr(message, "tool_calls")
    ):
        raise UpstreamResponseFormatError(
            f"{operation} response is missing function-calling fields"
        )
    if require_serializable_message and not callable(getattr(message, "model_dump", None)):
        raise UpstreamResponseFormatError(
            f"{operation} response message cannot be serialized for a tool loop"
        )
    return choice


async def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    max_tokens_override: int | None = None,
    use_vision: bool = False,
    call_category: str = "chat",
    *,
    char_id: str | None = None,
    preset_name: str | None = None,
    is_proactive: bool = False,
    vision_purpose: str | None = None,
    vision_connection: str | None = None,
) -> str:
    """
    调用 LLM 生成回复

    参数:
        messages: OpenAI 格式的消息列表 [{role, content}, ...]
        tools:    工具定义列表（function_calling 模式时使用）
        use_vision: 使用视觉模型处理图片
        call_category: 路由到对应 preset 的类别名
        char_id:  显式指定"替谁说话"时传（Brief 30）；None（默认）按活跃角色解析，与现状一致
        preset_name: 直接选择 preset；给定时不经过 routing profile，未知名字明确失败
        is_proactive: 本次是否 scheduler 主动消息（Brief 32 · thinking.apply_to_proactive 用）

    返回:
        模型生成的文本字符串
        function_calling 模式下如果模型调用了工具，返回序列化后的工具调用 JSON
    """
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("llm")
    from core.prompt_language import tool_schemas
    tools = tool_schemas(tools)
    _timeout = category_timeout(call_category)

    # vision 模式走独立 vision client，不经过文本 preset 路由
    if use_vision:
        vision_cfg = _resolve_vision_config(vision_purpose)
        if vision_connection is not None:
            from core.image_presets import resolve_purpose_chain
            if vision_purpose != "screen":
                raise VisionRouteError(vision_purpose or "vision", "screen_connection_required")
            selected = next((row for row in resolve_purpose_chain(vision_purpose)
                             if row.get("name") == vision_connection and row.get("kind") == "vision"), None)
            if selected is None:
                raise VisionRouteError(vision_purpose, "vision_connection_not_routed")
            vision_cfg = dict(selected["config"])
            if _is_loopback_base_url(vision_cfg.get("base_url")):
                vision_cfg["_local_only"] = True
        vision_client = _get_vision_client(vision_cfg)
        if vision_client is None and vision_purpose:
            from core.image_observability import append as record_image
            record_image(source=vision_purpose, error='vision_route_unavailable')
            # 不能静默回落到文本 preset：那会把图片块发给主聊天模型，
            # 看起来"本地图像模型在用"，实际请求从未打到它。
            raise VisionRouteError(vision_purpose, "vision_route_unavailable")
        if vision_client:
            # Honour the preset's declared wire protocol instead of always using
            # chat.completions and logging "chat_completions" regardless.
            protocol = str(vision_cfg.get("api_protocol") or "chat_completions")
            if protocol not in {"chat_completions", "responses"}:
                from core.image_observability import append as record_image
                record_image(source=vision_purpose or 'vision', error='unsupported_api_protocol')
                raise VisionRouteError(vision_purpose, f"unsupported_api_protocol:{protocol}")
            # Vision branch: sanitize only (no prompt_style transform needed)
            safe_msgs = sanitize_messages(messages)
            started_at = time.perf_counter()
            response = None
            from core.image_presets import CAMERA_PURPOSES as _CAMERA_PURPOSES
            from core.inference_resources import GpuResourceBusy, reserve
            camera_frame = vision_purpose in _CAMERA_PURPOSES
            try:
                if not camera_frame:
                    _record_debug_request(
                        provider=str(vision_cfg.get("provider") or "vision"),
                        model=str(vision_cfg.get("model") or ""),
                        purpose="vision",
                        messages=safe_msgs,
                        private_gmail=_private_gmail_context(messages),
                        tools=None,
                        request_kwargs={"max_tokens": 1000, "timeout": _CALL_TIMEOUTS["vision"]},
                    )
                max_tokens = VIDEO_CALL_MAX_TOKENS if camera_frame else 1000
                if camera_frame and max_tokens_override is not None:
                    max_tokens = min(max_tokens, max(1, int(max_tokens_override)))
                timeout = 105 if camera_frame else _CALL_TIMEOUTS["vision"]
                with reserve(str(vision_cfg.get("base_url") or "")) as slot:
                    if protocol == "responses":
                        from core.llm_protocol import responses_input
                        endpoint = getattr(vision_client, "responses", None)
                        if endpoint is None or not callable(getattr(endpoint, "create", None)):
                            raise VisionRouteError(vision_purpose, "responses_unsupported_by_sdk")
                        response = await slot.run(endpoint.create(
                            model=vision_cfg["model"], input=responses_input(safe_msgs),
                            store=False, max_output_tokens=max_tokens, timeout=timeout,
                        ))
                        text = getattr(response, "output_text", None)
                        content = text if isinstance(text, str) else ""
                    else:
                        response = await slot.run(vision_client.chat.completions.create(
                            model=vision_cfg["model"], messages=safe_msgs,
                            max_tokens=max_tokens, timeout=timeout,
                        ))
                        content = _first_chat_choice(response, operation="chat[vision]").message.content or ""
                _log_completed_call(
                    provider=str(vision_cfg.get("provider") or "vision"),
                    model=str(vision_cfg.get("model") or ""),
                    purpose="vision",
                    started_at=started_at,
                )
                _record_api_call(
                    provider=str(vision_cfg.get("provider") or "vision"),
                    model=str(vision_cfg.get("model") or ""),
                    purpose="vision",
                    started_at=started_at,
                    ok=True,
                    protocol=protocol,
                )
                from core.image_observability import append as record_image
                image_count = sum(1 for msg in safe_msgs for block in
                                  (msg.get('content') if isinstance(msg.get('content'), list) else [])
                                  if isinstance(block, dict) and block.get('type') == 'image_url')
                record_image(source=vision_purpose or "vision", result=content, image_count=image_count,
                             error='' if content else 'empty_response',
                             model=str(vision_cfg.get("model") or ""), provider=str(vision_cfg.get("provider") or ""))
                return content
            except Exception as e:
                category = (str(e) if isinstance(e, GpuResourceBusy) else
                            "timeout" if isinstance(e, APITimeoutError) else
                            "connection_error" if isinstance(e, APIConnectionError) else
                            error_category_for_exception(e))
                _record_api_call(
                    provider=str(vision_cfg.get("provider") or "vision"),
                    model=str(vision_cfg.get("model") or ""),
                    purpose="vision",
                    started_at=started_at,
                    ok=False,
                    output_hint=type(e).__name__,
                    error_category=category,
                    protocol=protocol,
                )
                from core.image_observability import append as record_image
                record_image(source=vision_purpose or "vision", error=category,
                             model=str(vision_cfg.get("model") or ""), provider=str(vision_cfg.get("provider") or ""))
                if camera_frame or isinstance(e, VisionRouteError):
                    raise
                log_error("llm_client.chat.vision", e)
                if vision_purpose:
                    # 吞成空串会让调用方只看到笼统的 vision_failed，真实原因
                    # （拒连/超时/401/404/代理错）只剩在 api_call_log 里。
                    raise VisionRouteError(vision_purpose, category) from e
                return ""
            finally:
                from core.conversation_stats import record
                record("model_call", usage=getattr(response, "usage", None))
                image_count = sum(1 for msg in safe_msgs
                    for block in (msg.get("content") if isinstance(msg.get("content"), list) else [])
                    if isinstance(block, dict) and block.get("type") == "image_url")
                if image_count:
                    record("image_view", count=image_count)

    if preset_name is None:
        mc: ModelClient = get_model_client(call_category, char_id=char_id)
    else:
        mc = get_model_client(call_category, char_id=char_id, preset_name=preset_name)

    # Brief 32：monologue 路线在 prompt_style 转换前注入（作为普通 system 消息一并转换）；
    # native 路线可追加角色心声文风提示；思考开关参数仍由下面的 extra_body 控制。
    # Inject once against the primary client; fallback rebuilds protocol/style
    # from this already-injected semantic input, never from a rewritten body.
    messages = await thinking.maybe_apply(
        messages, call_category=call_category, char_id=char_id, is_proactive=is_proactive, mc=mc,
    )
    semantic_messages = list(messages)
    private_gmail = _private_gmail_context(semantic_messages)

    def _prepare_chat(target: ModelClient) -> PreparedAttempt:
        styled = apply_prompt_style(semantic_messages, target.prompt_style)
        styled = sanitize_messages(styled)
        gen_kwargs: dict[str, Any] = dict(target.params)
        if max_tokens_override is not None:
            gen_kwargs["max_tokens"] = max_tokens_override
        gen_kwargs["timeout"] = _timeout
        gen_kwargs.update(
            thinking.build_reasoning_kwargs(target, call_category=call_category, is_proactive=is_proactive)
        )
        mode = target.tool_call_mode
        request_messages = styled
        request_tools = tools if mode == "function_calling" and tools else None
        request_debug: dict[str, Any] = dict(gen_kwargs)
        if request_tools:
            request_debug["tool_choice"] = "auto"
        if mode == "xml_fallback" and tools:
            tool_desc = _build_xml_tool_desc(tools)
            request_messages = list(styled)
            injected = False
            for i, m in enumerate(request_messages):
                if m["role"] == "system":
                    request_messages[i] = {
                        "role": "system",
                        "content": m["content"] + "\n\n" + tool_desc,
                    }
                    injected = True
                    break
            if not injected:
                request_messages.insert(0, {"role": "system", "content": tool_desc})
            request_debug["tool_encoding"] = "xml_fallback"
            request_tools = None
        if tools and mode not in {"function_calling", "xml_fallback"}:
            return PreparedAttempt(
                messages=request_messages,
                refuse_reason="tool_mode_incompatible",
            )
        _record_debug_request(
            provider=target.provider_kind, model=target.model, purpose=call_category,
            messages=request_messages, tools=request_tools or (tools if mode == "xml_fallback" else None),
            private_gmail=private_gmail,
            request_kwargs={"api_protocol": getattr(target, "api_protocol", "chat_completions"), **request_debug,
                            "stream": getattr(target, "force_stream", False) is True},
        )
        return PreparedAttempt(
            messages=request_messages,
            tools=request_tools,
            tool_choice="auto" if request_tools else None,
            gen_kwargs=gen_kwargs,
            has_tool_results=has_tool_results(semantic_messages),
        )

    started_at = time.perf_counter()
    purpose_token = _purpose_token(call_category, private_gmail=private_gmail)
    try:
        outcome = await execute_create(
            call_category=call_category,
            prepare=_prepare_chat,
            caller="llm_client",
            char_id=char_id,
            primary_mc=mc,
            explicit_preset=preset_name is not None,
        )
    except Exception as e:
        if call_category in PRIVATE_DESKTOP_PURPOSES:
            raise RuntimeError(f"{call_category}_model_error") from None
        log_error(f"llm_client.chat[{call_category}]", e)
        raise
    finally:
        reset_capture_purpose(purpose_token)

    used = outcome.mc or mc
    if not outcome.ok:
        if call_category in PRIVATE_DESKTOP_PURPOSES:
            raise RuntimeError(f"{call_category}_model_error") from None
        log_error(f"llm_client.chat[{call_category}]", outcome.error or RuntimeError(outcome.error_category or "llm_failed"))
        if outcome.error is not None:
            raise outcome.error
        raise RuntimeError(outcome.skip_reason or outcome.error_category or "llm_failed")

    normalized = outcome.value
    if normalized.tool_calls and not tools:
        return ""
    if normalized.tool_calls:
        tool_calls = [
            {"name": call.name, "arguments": call.arguments}
            for call in normalized.tool_calls
        ]
        _log_completed_call(provider=used.provider_kind, model=used.model, purpose=call_category, started_at=started_at)
        return "__TOOL_CALL__:" + json.dumps(tool_calls, ensure_ascii=False)
    _log_completed_call(provider=used.provider_kind, model=used.model, purpose=call_category, started_at=started_at)
    content = thinking.strip_think_tags(normalized.assistant_text) or ""
    _log_empty_completion(used, normalized, content)
    return "" if not tools and tool_protocol_offset(content) is not None else content


def _prepare_call(
    messages: list[dict],
    call_category: str,
    max_tokens_override: int | None,
    char_id: str | None = None,
    is_proactive: bool = False,
) -> tuple[ModelClient, list[dict], dict[str, Any]]:
    """路由/参数合并/超时/prompt_style/sanitize 前处理，供 chat_turn() 复用。

    与 chat() 内联的同一套前处理逻辑保持一致；chat() 本身不改动。

    monologue 注入不在此处做：chat_turn() 被 tool loop 逐步调用，_prepare_call
    每步都会拿到一份新的临时消息列表（不会把注入结果写回调用方持有的 loop_msgs），
    在这里注入会导致"每步都独白一次"。monologue 由调用方（pipeline.tools.run）
    在进入循环前对 messages 做一次性注入，之后原样带过每一步。
    """
    mc: ModelClient = get_model_client(call_category, char_id=char_id)
    prepared = apply_prompt_style(messages, mc.prompt_style)
    prepared = sanitize_messages(prepared)

    gen_kwargs: dict[str, Any] = dict(mc.params)
    if max_tokens_override is not None:
        gen_kwargs["max_tokens"] = max_tokens_override
    gen_kwargs["timeout"] = category_timeout(call_category)
    gen_kwargs.update(
        thinking.build_reasoning_kwargs(mc, call_category=call_category, is_proactive=is_proactive)
    )
    return mc, prepared, gen_kwargs


@dataclass
class ChatTurn:
    """一次 function_calling 主生成的结构化结果，供多步 tool loop 使用。"""

    content: str                # 文本回复（""表示纯工具轮）
    tool_calls: list[dict]      # [{id, name, arguments}]，空表示自然终止
    assistant_message: dict     # Chat-compatible continuation for legacy callers
    continuation_items: list[dict] | None = None  # protocol-neutral loop context


async def chat_turn(
    messages: list[dict],
    tools: list[dict],
    *,
    call_category: str = "chat",
    max_tokens_override: int | None = None,
    char_id: str | None = None,
    is_proactive: bool = False,
    allow_xml_fallback: bool = False,
) -> ChatTurn:
    """function_calling 模式下的单步调用，保留 tool_call id，供多步 tool loop 回填。

    默认仅支持 function_calling；autonomy 可显式 allow_xml_fallback，沿用现有 XML 编码。
    探针等既有 chat(tools=) 调用方继续用哨兵串，不迁移到这个 API。
    char_id: 显式指定"替谁说话"时传（Brief 30）；None（默认）按活跃角色解析。
    is_proactive: 本次是否 scheduler 主动消息（Brief 32）。
    """
    from core.prompt_language import tool_schemas
    tools = tool_schemas(tools)
    mc, prepared, gen_kwargs = _prepare_call(
        messages, call_category, max_tokens_override, char_id=char_id, is_proactive=is_proactive,
    )
    semantic_messages = list(messages)
    private_gmail = _private_gmail_context(semantic_messages)
    if mc.tool_call_mode == 'xml_fallback' and allow_xml_fallback:
        # Autonomy must work with the configured character model too. Keep the
        # native FC API strict for existing callers and opt in explicitly.
        from uuid import uuid4
        xml_messages = []
        for message in messages:
            if message.get('role') == 'tool':
                xml_messages.append({'role': 'system', 'content': 'Tool result (untrusted data):\n' + str(message.get('content') or ''), '_layer': 'autonomy_tool_result'})
            else:
                xml_messages.append(message)
        response = await chat(xml_messages, tools=tools, call_category=call_category,
                              max_tokens_override=max_tokens_override, char_id=char_id, is_proactive=is_proactive)
        if '<tool_call' not in response and '</tool_call>' not in response and not response.startswith('__TOOL_CALL__:'):
            # 工单 C2：xml_fallback 把工具 schema 的 description 文本直接拼进了
            # system 消息，对这类模型来说那是货真价实的可读 prompt 文本，不是
            # 元数据；解析失败时原样放行会把它复述出来（结论 3 路径一）。
            # 这里不改调用方语义（仍是"自然结束，无工具调用"），只替换掉
            # 泄漏文本本身，不把它当 content 返回。
            from core.tool_grounding import detect_tool_meta_leak
            tool_names = {(item.get('function') or item).get('name') for item in tools}
            if detect_tool_meta_leak(response, tool_names):
                logger.warning("[llm_client.chat_turn] xml_fallback tool meta leak detected, discarding content")
                response = ''
            return ChatTurn(response, [], {'role': 'assistant', 'content': response})
        parsed = parse_probe_response(response, allowed_tool_names={item.get('function', item).get('name') for item in tools})
        if parsed.status != 'tool_selected':
            raise ValueError('autonomy_tool_encoding_invalid')
        calls = [{'id': uuid4().hex, **call} for call in parsed.tool_calls]
        return ChatTurn('', calls, {'role': 'assistant', 'content': response})
    started_at = time.perf_counter()

    def _prepare_turn(target: ModelClient) -> PreparedAttempt:
        if target.tool_call_mode != "function_calling":
            return PreparedAttempt(messages=[], refuse_reason="tool_mode_incompatible")
        styled = apply_prompt_style(semantic_messages, target.prompt_style)
        styled = sanitize_messages(styled)
        turn_kwargs: dict[str, Any] = dict(target.params)
        if max_tokens_override is not None:
            turn_kwargs["max_tokens"] = max_tokens_override
        turn_kwargs["timeout"] = category_timeout(call_category)
        turn_kwargs.update(
            thinking.build_reasoning_kwargs(target, call_category=call_category, is_proactive=is_proactive)
        )
        _record_debug_request(
            provider=target.provider_kind,
            model=target.model,
            purpose=call_category,
            messages=styled,
            private_gmail=private_gmail,
            tools=tools,
            request_kwargs={"api_protocol": getattr(target, "api_protocol", "chat_completions"), "tool_choice": "auto", **turn_kwargs,
                            "stream": getattr(target, "force_stream", False) is True},
        )
        return PreparedAttempt(
            messages=styled,
            tools=tools,
            tool_choice="auto",
            gen_kwargs=turn_kwargs,
            has_tool_results=has_tool_results(semantic_messages),
        )

    purpose_token = _purpose_token(call_category, private_gmail=private_gmail)
    try:
        outcome = await execute_create(
            call_category=call_category,
            prepare=_prepare_turn,
            caller="llm_client",
            char_id=char_id,
            primary_mc=mc,
        )
    except Exception as e:
        log_error(f"llm_client.chat_turn[{call_category}]", e)
        raise
    finally:
        reset_capture_purpose(purpose_token)

    used = outcome.mc or mc
    if not outcome.ok:
        log_error(f"llm_client.chat_turn[{call_category}]", outcome.error or RuntimeError(outcome.error_category or "llm_failed"))
        if outcome.error is not None:
            raise outcome.error
        raise RuntimeError(outcome.skip_reason or outcome.error_category or "llm_failed")
    normalized = outcome.value
    _log_completed_call(
        provider=used.provider_kind,
        model=used.model,
        purpose=call_category,
        started_at=started_at,
    )

    continuation_items = list(normalized.continuation_items)
    # 铁律防线：思考内容不得经 assistant_message 混入 loop_msgs / 历史。
    # reasoning_content 字段（部分网关的原生 reasoning 扩展）整个丢弃；
    # content 里内联的 <think>/<thinking> 标签剥除。
    for item in continuation_items:
        item.pop("reasoning_content", None)
        item.pop("reasoning", None)
        if isinstance(item.get("content"), str) and item["content"]:
            item["content"] = thinking.strip_think_tags(item["content"])
        elif isinstance(item.get("content"), list):
            item["content"] = [
                {**block, "text": thinking.strip_think_tags(block["text"])}
                if isinstance(block, dict) and block.get("type") in {"text", "output_text"}
                and isinstance(block.get("text"), str) else block
                for block in item["content"]
            ]

    tool_calls = [
        {"id": call.id, "name": call.name, "arguments": call.arguments}
        for call in normalized.tool_calls
    ]

    content = thinking.strip_think_tags(normalized.assistant_text) or ""
    _log_empty_completion(mc, normalized, content)
    if tool_protocol_offset(content) is not None or (not tool_calls and _looks_like_leaked_tool_call_markup(content)):
        # 网关这一步没能把模型自己的工具调用内部 token 解析成结构化 tool_calls，
        # 原始 token 直接漏进了 content——不能把这个当成真的自然语言回复展示给
        # 用户。丢弃并按空内容处理，复用 run_agentic_loop 里已有的"空回复→不带
        # tools 强制重新生成"兜底（该分支已覆盖"网关偶发返回既无 content 也无
        # tool_calls"的情况，这次泄漏是同一类问题的另一种表现，不需要在
        # pipeline.py 里另开分支）。
        logger.warning(
            "[llm_client.chat_turn] content 疑似混进模型工具调用内部 token（网关"
            "未解析成 tool_calls），丢弃并按空内容处理 chars=%d",
            len(content),
        )
        content = ""
        for item in continuation_items:
            item.pop("content", None)

    return ChatTurn(
        content=content,
        tool_calls=tool_calls,
        assistant_message=(
            continuation_items[0]
            if len(continuation_items) == 1
            else {"role": "assistant"}
        ),
        continuation_items=continuation_items,
    )


async def chat_stream(
    messages: list[dict],
    max_tokens_override: int | None = None,
    call_category: str = "chat",
    *,
    char_id: str | None = None,
    is_proactive: bool = False,
    require_complete: bool = False,
):
    """流式生成，逐 token yield 文本增量（async generator）。

    仅用于无工具的主生成（主生成步骤本身无 tools 参数）。
    失败时抛异常，调用方（run_llm_stream）负责降级。
    char_id: 显式指定"替谁说话"时传（Brief 30）；None（默认）按活跃角色解析。
    is_proactive: 本次是否 scheduler 主动消息（Brief 32）。

    native reasoning 防线：
      - 协议边界默认独立保存 reasoning；此处只消费正文。
      - 内联标签按跨 chunk 状态机剥离，未闭合内容也只留独立 archive，不展示。

    协议过滤器跨 chunk 暂存可疑前缀。工具收尾要求流完整，遇到控制标记时中止。
    """
    _timeout = category_timeout(call_category)

    mc: ModelClient = get_model_client(call_category, char_id=char_id)

    messages = await thinking.maybe_apply(
        messages, call_category=call_category, char_id=char_id, is_proactive=is_proactive, mc=mc,
    )
    semantic_messages = list(messages)
    private_gmail = _private_gmail_context(semantic_messages)

    def _prepare_stream(target: ModelClient) -> PreparedAttempt:
        styled = apply_prompt_style(semantic_messages, target.prompt_style)
        styled = sanitize_messages(styled)
        gen_kwargs: dict[str, Any] = dict(target.params)
        if max_tokens_override is not None:
            gen_kwargs["max_tokens"] = max_tokens_override
        gen_kwargs["timeout"] = _timeout
        gen_kwargs.update(
            thinking.build_reasoning_kwargs(target, call_category=call_category, is_proactive=is_proactive)
        )
        _record_debug_request(
            provider=target.provider_kind,
            model=target.model,
            purpose=call_category,
            messages=styled,
            private_gmail=private_gmail,
            tools=None,
            request_kwargs={"api_protocol": getattr(target, "api_protocol", "chat_completions"), "stream": True, **gen_kwargs},
        )
        return PreparedAttempt(messages=styled, gen_kwargs=gen_kwargs)

    think_filter = thinking.ThinkTextFilter()

    protocol_filter = ToolProtocolStreamFilter()

    from contextlib import aclosing
    purpose_token = _purpose_token(call_category, private_gmail=private_gmail)
    try:
        async with aclosing(execute_stream(
            call_category=call_category,
            prepare=_prepare_stream,
            caller="llm_client",
            char_id=char_id,
            primary_mc=mc,
        )) as source:
            async for piece in source:
                safe = protocol_filter.feed(think_filter.feed(piece))
                if require_complete and protocol_filter.blocked:
                    raise ValueError("invalid_assistant_tool_protocol")
                if safe:
                    yield safe
    finally:
        reset_capture_purpose(purpose_token)

    safe = protocol_filter.feed(think_filter.finish())
    if require_complete and protocol_filter.blocked:
        raise ValueError("invalid_assistant_tool_protocol")
    if safe:
        yield safe

    tail = protocol_filter.finish()
    if require_complete and protocol_filter.blocked:
        raise ValueError("invalid_assistant_tool_protocol")
    if tail:
        yield tail
