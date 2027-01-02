"""
QQ 协议适配器
通过 WebSocket 连接 OneBot（OneBot 11 协议）
负责接收事件、发送消息、黑名单过滤
"""

import asyncio
import base64
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable

import aiohttp
import yaml

from core.config_loader import get_config
from core.error_handler import log_error

logger = logging.getLogger(__name__)

# 黑名单缓存（字符串列表）
_blacklist: list[str] = []
# 消息接收回调（由 main.py 通过 on_message 注入）
_message_callback: Callable | None = None
# WebSocket 连接对象
_ws: aiohttp.ClientWebSocketResponse | None = None
# 机器人自己的 QQ 号（用于判断 at 消息）
_self_id: str = ""
# 启动通知是否已发送（防止断线重连时重复发）
_startup_notify_sent: bool = False
# 等待 WS 响应的 pending futures（echo → Future）
_pending_responses: dict[str, "asyncio.Future"] = {}
_generation = secrets.token_hex(12)
_connection_state = {'last_error': '', 'retry_delay': 0, 'attempts': 0}


def connection_state():
    return dict(_connection_state)


def is_connected() -> bool:
    return _ws is not None and not _ws.closed


async def disconnect():
    """Revoke a connection and release its waiting requests."""
    global _ws, _self_id, _generation
    from core.qq_service import get_service
    service = get_service()
    if service and getattr(service, "social", None):
        await service.close_social()
    _generation = secrets.token_hex(12)
    ws, _ws = _ws, None
    _self_id = ''
    for future in list(_pending_responses.values()):
        if not future.done():
            future.set_result(None)
    _pending_responses.clear()
    if ws is not None and not ws.closed:
        await ws.close()


def _delivery_allowed():
    from core.qq_service import delivery_allowed
    return delivery_allowed()


def _load_blacklist():
    """加载黑名单，文件不存在时使用空列表"""
    from core.sandbox import get_paths
    global _blacklist
    try:
        bf = get_paths().blacklist()
        if bf.exists():
            with open(bf, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            _blacklist = [str(uid) for uid in data.get("blacklist", [])]
        else:
            _blacklist = []
    except Exception as e:
        log_error("qq_adapter._load_blacklist", e)
        _blacklist = []
    logger.info(f"[qq_adapter] 黑名单已加载，共 {len(_blacklist)} 条")


def is_blacklisted(user_id: str) -> bool:
    """判断用户是否在黑名单中"""
    return str(user_id) in _blacklist


def accepts_sender(user_id, account=None) -> bool:
    """Recheck queued events against the live account and blacklist."""
    return (bool(user_id) and str(user_id) != _self_id and not is_blacklisted(user_id)
            and (account is None or account == _self_id))


def on_message(callback: Callable):
    """
    注册消息接收回调

    callback 签名：async def callback(message: dict) -> None
    message 格式：
    {
        "user_id":     "123456",       # 发送者QQ号
        "group_id":    "789012",       # 群号（私聊为None）
        "content":     "消息内容",
        "sender_name": "用户昵称",
        "timestamp":   1234567890,
    }
    """
    global _message_callback
    _message_callback = callback


async def _confirmed_send(action, params):
    result = await ws_call(action, params)
    return bool(result and result.get("status") == "ok" and result.get("retcode") == 0)


async def send_message(target_id: str, content: str, is_group: bool = False):
    """
    发送消息到指定目标

    参数:
        target_id: 私聊时为 user_id，群聊时为 group_id
        content:   消息文本内容
        is_group:  True=群聊，False=私聊
    """
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("qq_send")
    from core.qq_service import message_delivery_allowed
    if not message_delivery_allowed(target_id, is_group):
        return
    if _ws is None or _ws.closed:
        logger.error("[qq_adapter] WebSocket 未连接，无法发送消息")
        return

    if is_group:
        action = "send_group_msg"
        params = {"group_id": int(target_id), "message": content}
    else:
        action = "send_private_msg"
        params = {"user_id": int(target_id), "message": content}

    return await _confirmed_send(action, params)


async def send_record(target_id: str, file: str, is_group: bool = False):
    """
    发送语音消息（OneBot 11 record 消息段）。

    参数:
        target_id — 私聊时为 user_id，群聊时为 group_id
        file      — 音频来源，支持：
                    "base64://<base64数据>"  内联 base64
                    "file:///path/to/file"   本地文件路径
                    "http://..."             远程 URL
        is_group  — True=群聊，False=私聊
    """
    from core.qq_service import message_delivery_allowed
    if not message_delivery_allowed(target_id, is_group):
        return
    if _ws is None or _ws.closed:
        logger.error("[qq_adapter] WebSocket 未连接，无法发送语音")
        return

    message_seg = [{"type": "record", "data": {"file": file}}]

    if is_group:
        action = "send_group_msg"
        params = {"group_id": int(target_id), "message": message_seg}
    else:
        action = "send_private_msg"
        params = {"user_id": int(target_id), "message": message_seg}

    return await _confirmed_send(action, params)


async def send_image(target_id: str, file_path: str, is_group: bool = False):
    """
    发送本地图片（OneBot 11 image 消息段）
    file_path: 本地绝对路径
    """
    from core.qq_service import message_delivery_allowed
    if not message_delivery_allowed(target_id, is_group):
        return
    if _ws is None or _ws.closed:
        logger.error("[qq_adapter] WebSocket 未连接，无法发送图片")
        return

    generation = _generation
    encoded = base64.b64encode(await asyncio.to_thread(Path(file_path).read_bytes)).decode("ascii")
    if generation != _generation or not message_delivery_allowed(target_id, is_group):
        return
    file_uri = f"base64://{encoded}"
    message_seg = [{"type": "image", "data": {"file": file_uri}}]

    if is_group:
        action = "send_group_msg"
        params = {"group_id": int(target_id), "message": message_seg}
    else:
        action = "send_private_msg"
        params = {"user_id": int(target_id), "message": message_seg}

    return await _confirmed_send(action, params)


def automatic_event(raw):
    sender = raw.get("sender")
    return (raw.get("automatic") is True or raw.get("is_bot") is True
            or isinstance(sender, dict) and sender.get("is_bot") is True)


def _parse_event(raw: dict) -> dict | None:
    """
    解析 OneBot 11 事件，统一格式化为内部消息结构

    只处理 message 类型事件
    群聊消息：只响应 at 机器人的消息
    黑名单用户：静默丢弃（返回 None）
    """
    # 只处理消息事件
    if raw.get("post_type") != "message" or automatic_event(raw):
        return None

    message_type = raw.get("message_type", "")
    if message_type not in ("group", "private"):
        return None
    user_id = str(raw.get("user_id", ""))
    if not user_id.isascii() or not user_id.isdecimal() or user_id.startswith("0"):
        return None
    if not accepts_sender(user_id, str(raw["self_id"]) if "self_id" in raw else None):
        return None
    if message_type == "private" and raw.get("group_id"):
        return None
    group_id = str(raw.get("group_id", "")) if message_type == "group" else None

    if group_id is not None and (
        not group_id.isascii() or not group_id.isdecimal() or group_id.startswith("0")
    ):
        return None

    from core.qq_admission import allowed
    if not allowed(user_id, group_id):
        return None

    # 提取消息内容
    raw_message = raw.get("raw_message", "") or ""
    message_array = raw.get("message", [])
    if isinstance(message_array, str):
        raw_message = raw_message or message_array
        message_array = []
    if not isinstance(message_array, list) or not isinstance(raw_message, str):
        return None

    # 处理消息数组格式（CQ码/消息段）
    content = _extract_text_content(raw_message, message_array)

    # 提取图片和文件信息
    image_urls = _extract_images(message_array)
    file_info = _extract_file(message_array)
    audio_url = next((str(seg.get("data", {}).get("url") or seg.get("data", {}).get("file") or "")
                      for seg in message_array if isinstance(seg, dict) and seg.get("type") == "record"), "")

    # 群聊：只响应 at 机器人的消息
    if message_type == "group":
        if not _self_id:
            logger.error("[qq_adapter] _self_id 未初始化，无法判断 @ 对象，丢弃群消息")
            return None
        pattern = rf"\[CQ:at,qq={re.escape(_self_id)}(?:,[^\]]*)?\]"
        text = _extract_text_content("", message_array)
        direct = any(isinstance(seg, dict) and seg.get("type") == "at"
                     and isinstance(seg.get("data"), dict)
                     and str(seg["data"].get("qq")) == _self_id for seg in message_array)
        if not direct and (not re.search(pattern, raw_message) or re.search(pattern, text)):
            return None
        content = (text if message_array else re.sub(pattern, "", raw_message)).strip()

    if not content and not image_urls and not file_info and not audio_url:
        return None

    # 提取发送者信息
    sender = raw.get("sender", {})
    sender_name = (
        sender.get("card") or      # 群名片
        sender.get("nickname") or  # 昵称
        user_id
    )

    return {
        "user_id": user_id,
        "_qq_account": _self_id,
        "_qq_received": min(time.time(), raw["time"]) if type(raw.get("time")) in (int, float) else time.time(),
        "_qq_generation": _generation,
        "group_id": group_id,
        "content": content,
        "sender_name": sender_name,
        "timestamp": raw.get("time", int(time.time())),
        "event_id": f"qq:{raw['message_id']}" if raw.get("message_id") is not None else "",
        "image_urls": image_urls,
        "file_info": file_info,
        "audio_url": audio_url,
    }


def receive_group_text(raw, *, character, account, ingress):
    """Explicit isolated OneBot text ingress. Never enqueue a legacy reply."""
    from core.social_inbox import Room, TextEvent
    if not account or str(raw.get("self_id", "")) != account:
        return None
    group = str(raw.get("group_id") or "")
    mid = str(raw.get("message_id") or "")
    if not group.isascii() or not group.isdecimal() or group.startswith("0") or not mid:
        return None
    room = Room(character, "onebot", account, group)
    if raw.get("post_type") == "notice" and raw.get("notice_type") == "group_recall":
        return ingress.accept(TextEvent(room, mid, None, "", withdrawn=True))
    sender = str(raw.get("user_id") or "")
    if (raw.get("post_type") != "message" or automatic_event(raw) or raw.get("message_type") != "group"
            or not sender.isascii() or not sender.isdecimal() or sender.startswith("0")
            or sender == account or is_blacklisted(sender)):
        return None
    segments = raw.get("message") or raw.get("raw_message") or ""
    if isinstance(segments, str):
        mentions = tuple(re.findall(r"\[CQ:at,qq=(\d+|all)(?:,[^\]]*)?\]", segments))
        reply = re.search(r"\[CQ:reply,id=(-?\d+)", segments)
        reply_to = reply[1] if reply else None
        body = re.sub(r"\[CQ:[^\]]*\]", "", segments)
    elif isinstance(segments, list):
        parts = [(seg.get("type"), seg["data"]) for seg in segments
                 if isinstance(seg, dict) and isinstance(seg.get("data"), dict)]
        mentions = tuple(str(d["qq"]) for kind, d in parts if kind == "at" and d.get("qq"))
        reply_to = next((str(d["id"]) for kind, d in parts if kind == "reply" and d.get("id")), None)
        body = "".join(str(d.get("text", "")) for kind, d in parts if kind == "text")
    else:
        return None
    if not body.strip() and not mentions:
        return None
    profile = raw.get("sender") or {}
    return ingress.accept(TextEvent(room, mid, sender, body,
        name=profile.get("card") or profile.get("nickname"), mentions=mentions,
        reply_to=reply_to, timestamp=raw.get("time")))


def _extract_text_content(raw_message: str, message_array: list) -> str:
    """
    从 OneBot 消息中提取纯文本内容

    优先使用 raw_message（字符串格式）
    raw_message 为空时从 message 数组中提取文本段
    """
    if raw_message:
        return raw_message

    # 从消息段数组中提取文本
    texts = []
    for seg in message_array:
        if isinstance(seg, dict) and seg.get("type") == "text":
            texts.append(seg.get("data", {}).get("text", ""))
    return "".join(texts)


def _extract_images(message_array: list) -> list:
    """从消息段中提取所有图片URL"""
    urls = []
    for seg in message_array:
        if isinstance(seg, dict) and seg.get("type") == "image":
            data = seg.get("data", {})
            url = data.get("url") or data.get("file", "")
            if url:
                urls.append(url)
    return urls


def _extract_file(message_array: list):
    """从消息段中提取文件信息"""
    for seg in message_array:
        if isinstance(seg, dict) and seg.get("type") == "file":
            data = seg.get("data", {})
            return {
                "name": data.get("file", ""),
                "url": data.get("url", ""),
                "file_id": data.get("file_id", ""),
                "size": data.get("file_size", 0),
            }
    return None


class OneBotAccountMismatch(ConnectionError):
    pass


def bridge_options(qq):
    host = qq.get('host', '127.0.0.1')
    host = f"[{host}]" if ":" in host else host
    url = f"{qq.get('scheme', 'ws')}://{host}:{qq.get('port', 3001)}{qq.get('path', '/')}"
    token = qq.get('access_token')
    return url, {'Authorization': f'Bearer {token}'} if token else {}


async def probe_bridge(qq):
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("qq_connect")
    url, headers = bridge_options(qq)

    async def check():
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.ws_connect(url, headers=headers) as ws:
                echo = secrets.token_hex(12)
                await ws.send_json({"action": "get_login_info", "echo": echo})
                async for msg in ws:
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        continue
                    event = json.loads(msg.data)
                    if not isinstance(event, dict) or event.get("echo") != echo:
                        continue
                    data = event.get("data") or {}
                    account = str(data.get("user_id") or "") if isinstance(data, dict) else ""
                    if event.get("status") == "ok" and account.isdecimal() and int(account):
                        if qq.get("expected_account") and str(qq["expected_account"]) != account:
                            return {"ok": False, "error": "OneBotAccountMismatch", "account": account}
                        return {"ok": True, "account": account}
                    return {"ok": False, "error": "login_unavailable"}
                return {"ok": False, "error": "connection_closed"}

    try:
        return await asyncio.wait_for(check(), 8)
    except aiohttp.WSServerHandshakeError as exc:
        return {"ok": False, "error": f"HTTP {exc.status}"}
    except (aiohttp.ClientError, OSError, ValueError, asyncio.TimeoutError) as exc:
        return {"ok": False, "error": type(exc).__name__}


async def connect_and_listen():
    """
    连接 OneBot WebSocket 并持续监听事件

    断线后退避重连；配置关闭、静音或切换地址后退出。
    """
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("qq_connect")
    global _ws, _self_id, _generation

    from core.qq_service import connection_settings
    reason, signature = connection_settings()
    if reason:
        logger.debug('[qq_adapter] connection skipped: %s', reason)
        return
    _load_blacklist()
    ws_url, headers = bridge_options(get_config().get('qq') or {})
    logger.info("[qq_adapter] Connecting to OneBot (%s)", signature[3])

    backoff = (5, 15, 30, 60, 120, 300)
    failures = 0
    while True:  # 自动重连循环
        reason, current = connection_settings()
        if reason or current != signature:
            return
        try:
            _connection_state['attempts'] += 1
            async with aiohttp.ClientSession(trust_env=False) as session:
                async with session.ws_connect(
                    ws_url, headers=headers,
                    heartbeat=30,        # 30秒心跳，保活连接
                    timeout=aiohttp.ClientWSTimeout(ws_close=10),
                ) as ws:
                    _generation = secrets.token_hex(12)
                    _self_id = ''
                    await _fetch_self_id(ws)
                    if not _self_id or _self_id == '0':
                        raise ConnectionError('login_unavailable')
                    if signature[-1] and _self_id != signature[-1]:
                        raise OneBotAccountMismatch()
                    _ws = ws
                    failures = 0
                    _connection_state.update(last_error='', retry_delay=0)
                    logger.info(f"[qq_adapter] 已成功连接到 OneBot")

                    from core.qq_service import get_service
                    service = get_service()
                    if service and _self_id:
                        service.refresh_social()

                    # 发送启动通知（仅首次连接，重连时不重复发）
                    global _startup_notify_sent
                    if not _startup_notify_sent:
                        _startup_notify_sent = True
                        asyncio.create_task(send_startup_notify())

                    # 开始监听消息
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await _handle_raw_message(msg.data, socket=ws)
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            break
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                            break

        except Exception as e:
            # Expected disconnects have one bounded warning per attempt, not
            # a second error.log stack trace on every reconnect.
            reason, current = connection_settings()
            if not reason and current == signature:
                _connection_state['last_error'] = type(e).__name__
                logger.debug('[qq_adapter] connection error type=%s', type(e).__name__)
        finally:
            await disconnect()

        reason, current = connection_settings()
        if reason or current != signature:
            return
        delay = backoff[min(failures, len(backoff) - 1)]
        failures += 1
        _connection_state['last_error'] = _connection_state['last_error'] or 'connection_closed'
        _connection_state['retry_delay'] = delay
        logger.warning('[qq_adapter] connection unavailable; retry in %ss', delay)
        if not await _wait_for_reconnect(delay, signature):
            return


async def _wait_for_reconnect(delay, signature):
    from core.qq_service import connection_settings
    for _ in range(delay):
        reason, current = connection_settings()
        if reason or current != signature:
            return False
        await asyncio.sleep(1)
    reason, current = connection_settings()
    return not reason and current == signature


async def _fetch_self_id(ws: aiohttp.ClientWebSocketResponse):
    """向 OneBot 发送 get_login_info 请求，获取机器人自身 QQ 号"""
    global _self_id
    try:
        payload = {"action": "get_login_info", "echo": "get_self_id"}
        await ws.send_str(json.dumps(payload))
        # 等待响应（简单轮询，最多等3秒）
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 3
        while loop.time() < deadline:
            msg = await asyncio.wait_for(ws.receive(), timeout=deadline - loop.time())
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                break
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("echo") == "get_self_id" and data.get("status") == "ok":
                    _self_id = str(data["data"]["user_id"])
                    logger.info(f"[qq_adapter] 机器人 QQ 号: {_self_id}")
                    return
    except asyncio.TimeoutError:
        pass
    except Exception as e:
        from core.qq_service import is_expected_disabled
        if not is_expected_disabled():
            log_error("qq_adapter._fetch_self_id", e)
    from core.qq_service import is_expected_disabled
    if is_expected_disabled():
        return
    logger.warning("[qq_adapter] 未能获取机器人自身 QQ 号，群聊 at 过滤可能失效")


async def ws_call(action: str, params: dict | None = None, timeout: float = 5.0, *, report_blocked=False) -> dict | None:
    """
    向 OneBot 发送 WebSocket API 请求并等待响应。

    参数：
        action  — OneBot 11 动作名，如 "get_group_list"
        params  — 请求参数字典
        timeout — 等待响应超时秒数
    返回：
        响应 dict（含 status / data），超时或未连接返回 None
    """
    blocked = {"status": "blocked"} if report_blocked else None
    if not _delivery_allowed() or not is_connected():
        return blocked
    ws = _ws
    echo = _generation + ":" + secrets.token_hex(16)
    values = dict(params or {})
    sending = action in {"send_msg", "send_private_msg", "send_group_msg", "send_forward_msg",
                         "send_private_forward_msg", "send_group_forward_msg"}
    if not sending and not action.startswith(("get_", "can_")):
        return blocked
    if sending:
        from core.no_outbound import assert_outbound_allowed
        from core.qq_service import message_delivery_allowed, reply_origin, part_key
        from core import qq_guard
        assert_outbound_allowed("qq_send")
        group = action.startswith("send_group_") or (not action.startswith("send_private_") and
                (values.get("message_type") == "group" or "group_id" in values))
        target = str(values.get("group_id" if group else "user_id", ""))
        if (not _self_id or not target.isascii() or not target.isdecimal() or target.startswith("0")
                or ("user_id" if group else "group_id") in values
                or values.get("message_type", "group" if group else "private") != ("group" if group else "private")
                or not message_delivery_allowed(target, group)):
            return blocked
        body = values.get("messages" if "forward" in action else "message")
        if not isinstance(body, (list, str)) or not body:
            return blocked
        if isinstance(body, str) and "forward" not in action:
            values["message"] = [{"type": "text", "data": {"text": body}}]
        source, peer, created = reply_origin()
        if not qq_guard.reserve(echo, _generation, _self_id, ("g:" if group else "p:")+target,
                                body, source, peer, created=created, part=part_key(body, action)):
            return blocked

    future = asyncio.get_running_loop().create_future()
    _pending_responses[echo] = future
    state, result = "unknown", None
    try:
        if sending and (ws is not _ws or not message_delivery_allowed(target, group)):
            state = "cancelled"
            return blocked
        payload = {"action": action, "params": values, "echo": echo}
        async with aiohttp.helpers.ceil_timeout(timeout):
            await ws.send_str(json.dumps(payload, ensure_ascii=False))
        if sending:
            qq_guard.finish(echo, "written")
        result = await asyncio.wait_for(future, timeout)
        if sending and result:
            if result.get("status") == "failed" or result.get("retcode") not in (0, None, 1):
                state = "rejected"
            elif (result.get("status") == "ok" and result.get("retcode") == 0
                  and isinstance(result.get("data"), dict) and result["data"].get("message_id") not in (None, "", 0)):
                state = "confirmed"
            else:
                return None
        return result
    except (asyncio.TimeoutError, ConnectionError, aiohttp.ClientError):
        return None
    except Exception as e:
        logger.warning("QQ request interrupted: %s", type(e).__name__)
        return None
    finally:
        _pending_responses.pop(echo, None)
        if sending:
            qq_guard.finish(echo, state, result)


async def _handle_raw_message(raw_str: str, *, social=None, connection=None, socket=None):
    """解析原始 WebSocket 消息，优先匹配 pending 请求，再分发为事件"""
    try:
        raw = json.loads(raw_str)
    except json.JSONDecodeError:
        return

    if not isinstance(raw, dict) or (socket is not None and socket is not _ws):
        return
    # 响应匹配：有 echo 且在等待队列中
    echo = raw.get("echo")
    if isinstance(echo, str) and echo in _pending_responses and "post_type" not in raw:
        fut = _pending_responses.pop(echo)
        if not fut.done():
            fut.set_result(raw)
        return  # 不再作为消息事件分发

    if echo is not None:
        return
    if (raw.get("post_type") == "notice" and raw.get("notice_type") in ("group_ban", "group_decrease")
            and _self_id and str(raw.get("self_id")) == _self_id and str(raw.get("user_id")) == _self_id
            and str(raw.get("group_id", "")).isdecimal()):
        from core import qq_guard
        qq_guard.group_notice(_self_id, "g:"+str(raw["group_id"]), raw)
        return
    if social is None and socket is not None:
        from core.qq_service import get_service
        service = get_service()
        if service and service.route_social(raw):
            return
    guests = getattr(social, "guests", None)
    if guests is not None and guests.handle(connection, raw):
        return
    # A selected external session owns group frames, even when admission fails.
    # Never fall through to a second generation pipeline.
    if social is not None and (raw.get("message_type") == "group"
                               or raw.get("notice_type") == "group_recall"):
        social.enqueue(connection, raw)
        return
    message = _parse_event(raw)
    if message and _message_callback:
        await _message_callback(message)


def reload_blacklist():
    """热重载黑名单（admin 修改后调用）"""
    _load_blacklist()
    logger.info("[qq_adapter] 黑名单已热重载")


async def send_startup_notify():
    """
    连接成功后发送启动通知
    读取 config.notify，若 enabled=true 则向 target_qq 发送 message
    """
    cfg = get_config().get("notify", {})
    if not cfg.get("enabled", False):
        return

    target_qq = str(cfg.get("target_qq", ""))
    message = cfg.get("message", "")
    if not target_qq or not message:
        logger.warning("[qq_adapter] notify 配置不完整，跳过启动通知")
        return

    # 稍等一下，确保 WebSocket 连接稳定
    generation = _generation
    await asyncio.sleep(1)
    if generation != _generation:
        return False
    return await send_message(target_qq, message, is_group=False)
