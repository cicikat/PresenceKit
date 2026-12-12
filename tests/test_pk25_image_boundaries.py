"""No real network: assert destination, size, and publication boundaries."""
import asyncio
import socket
from unittest.mock import AsyncMock

import aiohttp
import pytest

from core.image_protocol import download, result, routes
from core.image_protocol.errors import GenerationError
from core.tools import chat_artifacts as artifacts


@pytest.mark.parametrize("url", [
    "http://localhost/", "http://10.0.0.1/", "https://[::1]/", "http://127.0.0.1/",
    "http://[::ffff:10.0.0.1]/", "http://user@cdn.invalid/", "http://127.1/",
    "file:///sample", "http://169.254.169.254/", "http://192.168.3.1/",
    "http://cdn.invalid:8888/", "https://[fe80::1]/", "https://[64:ff9b::a00:1]/",
])
def test_reject_before_connect(url):
    with pytest.raises(GenerationError, match="安全"):
        download.target(url)


@pytest.mark.asyncio
async def test_pinned_connection_retains_tls_and_never_uses_cookies_or_keys(monkeypatch):
    loop = asyncio.get_running_loop()
    resolver = AsyncMock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(loop, "getaddrinfo", resolver)
    checked = []

    class BoundaryReached(Exception):
        pass

    async def stop(connector, *a, addr_infos, req, **kw):
        checked.append((addr_infos[0][4], req.headers["Host"], kw["server_hostname"]))
        assert "Authorization" not in req.headers and "Cookie" not in req.headers
        raise BoundaryReached

    monkeypatch.setattr(aiohttp.TCPConnector, "_wrap_create_connection", stop)
    with pytest.raises(BoundaryReached):
        await download.download("https://cdn.invalid/image?sig=x%2By", 128)
    assert checked == [(("8.8.8.8", 443), "cdn.invalid", "cdn.invalid")]
    assert resolver.await_count == 1
    resolver.return_value.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 443)))
    with pytest.raises(GenerationError, match="安全"):
        await download.download("https://cdn.invalid/image", 128)
    assert len(checked) == 1


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.urls = []

    def get(self, url, allow_redirects):
        assert not allow_redirects
        self.urls.append(str(url))
        self.status, self.headers = next(self.responses)
        self.content = self
        self.content_length = None
        return self

    async def iter_chunked(self, size):
        yield b"123"
        yield b"456"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


@pytest.mark.asyncio
async def test_revalidate_every_hop_and_cap_even_without_content_length():
    url = download.target("https://cdn.invalid/a")
    for dest in ("http://cdn.invalid/b", "https://192.168.1.1/b", "//localhost/b"):
        session = Session([(302, {"Location": dest})])
        with pytest.raises(GenerationError, match="安全"):
            await download._fetch(session, url, 8)
        assert session.urls == [str(url)]
    session = Session([(302, {"Location": "/b"})] * 5)
    with pytest.raises(GenerationError, match="安全"):
        await download._fetch(session, url, 8)
    assert len(session.urls) == 4
    with pytest.raises(GenerationError, match="超限"):
        await download._fetch(Session([(200, {})]), url, 5)
    session = Session([(307, {"Location": "/b"}), (200, {"Content-Type": "text/html"})])
    assert await download._fetch(session, url, 6) == b"123456"
    assert session.urls[-1] == "https://cdn.invalid/b"


def test_limit_before_and_after_decode(monkeypatch):
    def no_decode(*args):
        raise AssertionError("should reject before allocating decoded bytes")

    with monkeypatch.context() as m:
        m.setattr(result.base64, "b64decode", no_decode)
        with pytest.raises(GenerationError, match="超限"):
            result.decode("QUJDQUJD", 3)
    with pytest.raises(GenerationError, match="超限"):
        result.decode("QUJD", 2)


@pytest.mark.parametrize("failure", ["second_file", "lookup", "index"])
def test_atomic_batch_rollback_and_existing_card_preserved(sandbox, monkeypatch, failure):
    artifacts.begin_turn_collection()
    scope = {"user_id": "u1", "char_id": "a"}
    old = artifacts.store_generated_image(b"first", **scope)
    root = artifacts.get_paths().chat_artifacts_dir("u1", char_id="a")
    originals = set(root.iterdir())
    lookup = artifacts._lookup_path(old["id"]).parent
    old_lookups = set(lookup.iterdir())
    write = artifacts.safe_write_bytes

    def fail(*args):
        raise OSError("simulated write failed")

    if failure == "second_file":
        monkeypatch.setattr(artifacts, "safe_write_bytes", lambda path, data: data != b"bad" and write(path, data))
    else:
        monkeypatch.setattr(artifacts, "_store_index" if failure == "index" else "_record_lookup", fail)
    with pytest.raises(OSError):
        artifacts.store_generated_images([(b"ok", ".png"), (b"bad", ".jpg")], **scope)
    assert set(root.iterdir()) == originals
    assert set(lookup.iterdir()) == old_lookups
    assert artifacts.drain_turn_artifacts() == [old]
    assert artifacts.get_artifact_record(old["id"], uid="u1", char_id="a")


def test_instance_and_late_cache_write_isolation(monkeypatch, tmp_path):
    p = {"name": "x", "base_url": "https://sample.invalid", "model": "m"}
    monkeypatch.setattr(routes.config_loader, "get_config_path", lambda: tmp_path / "a")
    ticket = routes.routes(p, "char", False)[2]
    routes.remember(ticket, "chat")
    monkeypatch.setattr(routes.config_loader, "get_config_path", lambda: tmp_path / "b")
    assert not routes.routes(p, "char", False)[1]
    monkeypatch.setattr(routes.config_loader, "get_config_path", lambda: tmp_path / "a")
    assert routes.routes(p, "char", False)[1]
    routes.capabilities(p, "char", clear=True)
    routes.remember(ticket, "chat")
    assert not routes.routes(p, "char", False)[1]
