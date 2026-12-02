"""Read-only adapter for xpzouying/xiaohongshu-mcp's HTTP detail API."""
import asyncio
import json
import logging
import re
import random
import time
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from core.config_loader import get_config
from core.tools.tool_result import ToolResult, sanitize_for_prompt

logger = logging.getLogger(__name__)
_HOSTS = {'xhslink.com', 'www.xhslink.com', 'xhslink.cn', 'www.xhslink.cn', 'xiaohongshu.com', 'www.xiaohongshu.com'}
_read_busy = False
_next_read_at = 0.0


def settings(cfg=None):
    from core.xiaohongshu_service import status
    cfg = get_config() if cfg is None else cfg
    raw = cfg.get('xiaohongshu', {})
    enabled = cfg.get('tools', {}).get('read_xiaohongshu', False)
    if isinstance(enabled, dict):
        enabled = enabled.get('enabled', False)
    address = str(raw.get('reader_url') or '').rstrip('/')
    return {'enabled': bool(enabled), 'reader_url': address,
            'local_service': bool(raw.get('local_service', False)), 'local_runtime': status(),
            'max_comments': max(1, min(30, int(raw.get('max_comments', 10)))),
            'max_images': max(0, min(4, int(raw.get('max_images', 2)))),
            'configured': bool(address), 'effective': bool(enabled and address),
            'busy': _read_busy, 'cooldown_seconds': max(0, int(_next_read_at - time.monotonic())),
            'blocking_reason': 'disabled' if not enabled else '' if address else 'reader_not_configured',
            'remote_status': 'not_checked', 'observation_url': '/observability/api-calls?caller=read_xiaohongshu'}


def share_url(text: str):
    for value in re.findall(r'https?://[^\s<>"\u3000]+', text):
        value = value.rstrip('，。！；、）)]}')
        parsed = urlsplit(value)
        if parsed.hostname in _HOSTS and not parsed.username and not parsed.password and parsed.port in (None, 80, 443):
            return value
    raise ValueError('invalid_share')


async def resolve_share(client, text):
    url = share_url(text)
    for _ in range(6):
        parsed = urlsplit(url)
        match = re.search(r'/(?:explore|discovery/item)/([a-fA-F0-9]{24})(?:/|$)', parsed.path)
        token = parse_qs(parsed.query).get('xsec_token', [''])[0]
        if match:
            if not token:
                raise ValueError('missing_share_token')
            return match.group(1), token
        response = await client.get(url, follow_redirects=False)
        if response.is_redirect and response.headers.get('location'):
            url = share_url(urljoin(url, response.headers['location']))
            await asyncio.sleep(random.uniform(1, 2))
            continue
        raise ValueError('share_unavailable')
    raise ValueError('too_many_redirects')


def normalize(payload, note_id, max_comments):
    if not isinstance(payload, dict) or payload.get('success') is not True:
        raise ValueError('reader_rejected')
    data = payload.get('data', {})
    detail = data.get('data', data)
    note = detail.get('note')
    if not isinstance(note, dict) or note.get('noteId') != note_id:
        raise ValueError('invalid_note')
    comments = detail.get('comments')
    available = isinstance(comments, dict) and isinstance(comments.get('list'), list)
    items = comments['list'] if available else []
    unique_items = []
    seen_ids = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        identifier = str(item.get('id') or '')
        if identifier and identifier in seen_ids:
            continue
        if identifier:
            seen_ids.add(identifier)
        unique_items.append(item)
    images = []
    for index, item in enumerate((note.get('imageList') or [])[:60],1):
        if not isinstance(item,dict):
            images.append({'index':index,'url':'','description':'','status':'unavailable'})
            continue
        url = item.get('urlDefault') or item.get('urlPre') or ''
        parsed = urlsplit(url)
        host = parsed.hostname or ''
        if parsed.scheme in {'http', 'https'} and not parsed.username and not parsed.password and parsed.port in (None,80,443) and (host == 'xhscdn.com' or host.endswith('.xhscdn.com')):
            images.append({'index':index,'url': url, 'description': '', 'status': 'not_analyzed'})
        else:
            images.append({'index':index,'url':'','description':'','status':'unavailable'})
    interactions=note.get('interactInfo') or {}
    def total(key):
        value=interactions.get(key)
        text=str(value) if value is not None else ''
        return int(text) if re.fullmatch(r'\d{1,12}',text) else None
    author=note.get('user') or {}
    return {'note_id': note_id, 'source_url': f'https://www.xiaohongshu.com/explore/{note_id}',
            'title': str(note.get('title') or '')[:400], 'content': str(note.get('desc') or '')[:24000],
            'author_id':author.get('userId') if re.fullmatch(r'[a-fA-F0-9]{24}',str(author.get('userId') or '')) else None,
            'author_name':str(author.get('nickname') or author.get('nickName') or '')[:80],
            'total_comments':total('commentCount'),'likes':total('likedCount'),'favorites':total('collectedCount'),
            'counts_display':{k:str(interactions.get(k) or '')[:30] for k in ('commentCount','likedCount','collectedCount')},
            'image_count':len(note['imageList']) if isinstance(note.get('imageList'),list) else None,
            'images': images, 'comments': [
                {'id':str(item.get('id') or '')[:100], 'content': str(item.get('content') or '')[:2000],
                 'replies': [str(reply.get('content') or '')[:500] for reply in (item.get('subComments') or [])[:3] if isinstance(reply,dict)]}
                for item in unique_items[:max_comments]],
            'comments_status': 'sample' if available else 'unavailable',
            'has_more_comments': comments.get('hasMore') if available and isinstance(comments.get('hasMore'), bool) else None}


_OFFLINE_WARN_INTERVAL = 600
_offline_warned_at: dict = {}


def _warn_reader_offline(reader_url):
    """读取服务失联：同一地址 10 分钟内只记一条 warning，避免刷屏。"""
    now = time.monotonic()
    last = _offline_warned_at.get(reader_url)
    if last is not None and now - last < _OFFLINE_WARN_INTERVAL:
        return
    _offline_warned_at[reader_url] = now
    logger.warning('[xiaohongshu] 读取服务 %s 无响应（可能未启动 Docker 容器或本地读取进程）', reader_url)


async def read_post(share: str='', *, user_id=None, char_id=None, read_id='') -> ToolResult:
    global _read_busy, _next_read_at
    cfg = settings()
    if not cfg['effective']:
        return _failure(cfg['blocking_reason'])
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed('read_xiaohongshu')
    if _read_busy or time.monotonic() < _next_read_at:
        return _failure('cooldown')
    _read_busy = True
    started = time.monotonic()
    error = ''
    try:
        async def fetch():
            async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
                if read_id:
                    from core.tools.xiaohongshu_continuation import reference
                    row=reference(user_id,char_id,read_id)
                    note_id,token=row['note_id'],row['token']
                else:
                    note_id, token = await resolve_share(client, share)
                try:
                    response = await client.post(cfg['reader_url'] + '/api/v1/feeds/detail', json={
                        'feed_id': note_id, 'xsec_token': token, 'load_all_comments': False,
                        'comment_config': {'max_comment_items': cfg['max_comments'],
                                           'click_more_replies': False, 'scroll_speed': 'normal'},
                    }, timeout=55, follow_redirects=False)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    _warn_reader_offline(cfg['reader_url'])
                    raise ValueError('reader_offline') from exc
                if response.status_code in (401, 403, 429):
                    raise ValueError('login_or_rate_limit')
                if response.status_code != 200:
                    raise ValueError('reader_http_error')
                result = normalize(response.json(), note_id, cfg['max_comments'])
            from core.media_processor import process_image
            from core.image_recognition import view as recognition_view
            image_limit = cfg['max_images'] if recognition_view(get_config())['effective'] else 0
            for image in result['images'][:image_limit]:
                try:
                    await asyncio.sleep(random.uniform(1, 2))
                    from core.image_observability import attributed
                    with attributed('xiaohongshu'):
                        description = await asyncio.wait_for(process_image(image['url'], uid=user_id, char_id=char_id), timeout=12)
                    image['description'] = str(description or '')[:3000]
                    image['status'] = 'analyzed' if description else 'unavailable'
                except Exception:
                    image['status'] = 'unavailable'
            # Balanced sections keep image/comment evidence when a post is long.
            from core.tools.xiaohongshu_continuation import cache, status_header
            handle=cache(user_id,char_id,result,token,cfg['reader_url']) if user_id and char_id else ''
            result['read_id']=handle
            lines = [status_header(result), f'read_id={handle}；可调用评论续读、后续图片、帖主主页标题工具。',result['source_url'], '正文摘录：' + result['title'][:60] + '\n' + result['content'][:450],
                     f"图片共{len(result['images'])}张："]
            for i, image in enumerate(result['images'][:4], 1):
                lines.append(f"图{i}: " + (image['description'][:100] if image['status'] == 'analyzed' else '尚未成功识别，不能推断图中内容'))
            lines.append('评论：仅已加载样本（含部分楼中楼），不代表全部评论。' if result['comments_status'] == 'sample' else '评论未取得，不能说没有评论。')
            budget = max(10, 500 // max(1, len(result['comments'])))
            for item in result['comments']:
                lines.append((item['content'] + (' / 回复：' + '；'.join(item['replies']) if item['replies'] else ''))[:budget])
            summary = '\n'.join(lines)
            return ToolResult(raw_data=json.dumps(result, ensure_ascii=False), safe_summary=sanitize_for_prompt(summary),
                              meta={'generated_at': time.time(), 'validity': 'current_turn', 'truncated': True,'read_id':handle})
        return await asyncio.wait_for(fetch(), timeout=90)
    except asyncio.CancelledError:
        error = 'cancelled'
        raise
    except (TimeoutError, httpx.TimeoutException):
        error = 'timeout'
    except ValueError as exc:
        error = str(exc) if str(exc) in {'invalid_share', 'missing_share_token', 'share_unavailable', 'too_many_redirects', 'reader_http_error', 'reader_rejected', 'invalid_note', 'login_or_rate_limit', 'reader_offline','read_id_unavailable'} else 'invalid_response'
    except Exception:
        error = 'reader_unavailable'
    finally:
        _read_busy = False
        _next_read_at = time.monotonic() + (300 if error in {'login_or_rate_limit', 'reader_rejected'} else random.uniform(15, 25))
        from core.api_call_log import append
        append(caller='read_xiaohongshu', purpose='read_post', provider='xiaohongshu-mcp', model='feed_detail',
               duration_ms=int((time.monotonic() - started) * 1000), ok=not error, error_category=error)
    return _failure(error)


def _failure(reason):
    hints = {'disabled': '小红书读取未开启。', 'reader_not_configured': '尚未配置小红书读取服务。',
             'read_id_unavailable':'续读引用已过期、已重启或不属于当前用户/角色，请重新首读。',
             'comment_ids_unavailable':'服务没有返回稳定评论ID，无法可靠去重续读，不会把重抓首屏当新评论。',
             'comment_limit_reached':'本次读取已达到300条有界加载上限，请改看其他帖子。',
             'profile_unsupported':'读取服务不支持该公开主页接口或返回格式；无法声称读过后续标题。',
             'author_unavailable':'帖子没有提供可核验的帖主引用，不能猜测其主页。',
             'no_new_comments':'扩大滚动加载后没有取得新评论，无法确认下一页；不会重复报告已读评论。',
             'invalid_count':'评论每次1..30条，主页标题每次1..20条；样本游标为0..100。',
             'invalid_image_range':'图片从原帖1起编号，每次1..4张。',
             'cooldown': '小红书读取正在执行或冷却中，请稍后再试；不会并发重复请求。',
             'login_or_rate_limit': '小红书登录、访问限制或限流阻止了读取，已冷却五分钟，请先检查登录状态。',
             'missing_share_token': '链接缺少访问参数，请重新复制完整分享链接。',
             'invalid_share': '没有找到有效的小红书分享链接。',
             'reader_offline': '小红书读取服务没有响应（可能没有启动 Docker 容器或本地读取进程），请先启动读取服务。'}
    text = hints.get(reason, '未能读取帖子，请检查读取服务及其登录状态，或重新复制分享链接。')
    return ToolResult(raw_data='', safe_summary=text,
                      meta={'execution_status': 'outcome_unknown', 'validity': 'execution_failed', 'failure_reason': reason})
