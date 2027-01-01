"""Deliver only the safe prose prefix. The HTTP result is the committed final."""
from contextlib import aclosing
import logging
import re
from time import perf_counter

logger = logging.getLogger(__name__)
_CONTROL = re.compile(r"<(?:dream|scenario)_control\b[^>]*>.*?(?:</(?:dream|scenario)_control\s*>|$)", re.S | re.I)


def visible(text):
    return _CONTROL.sub("", text).strip()


async def generate(messages, char_id, msg_id, current, timings):
    from channels import ui_push
    from core import llm_client
    started = perf_counter()
    parts = []
    pushing = bool(msg_id and ui_push.any_connected())
    announced = False
    if pushing:
        try:
            async with aclosing(llm_client.chat_stream(messages, char_id=char_id, require_complete=True)) as stream:
                async for piece in stream:
                    if not piece:
                        continue
                    if not parts:
                        timings["first_chunk_ms"] = round((perf_counter() - started) * 1000)
                    parts.append(piece)
                    if not pushing:
                        continue
                    prefix, marker, _ = piece.partition("<")
                    if prefix:
                        if not current():
                            return ""
                        try:
                            if not announced:
                                await ui_push.push_stream_start(msg_id, char_id=char_id, domain="dream")
                                announced = True
                            await ui_push.push_stream_delta(msg_id, prefix)
                        except Exception:
                            pushing = False
                    if marker:
                        pushing = False
        except Exception:
            if parts:
                raise
            logger.info("Dream stream unavailable before first chunk")
        finally:
            if announced:
                try:
                    await ui_push.push_stream_end(msg_id)
                except Exception:
                    logger.debug("Dream stream disconnected")
    if not parts:
        parts.append(await llm_client.chat(messages, call_category="chat", char_id=char_id))
    timings["model_ms"] = round((perf_counter() - started) * 1000)
    return "".join(parts)
