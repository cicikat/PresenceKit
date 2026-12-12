"""PK-23B: an optional pre-provisioned, single-scope subscription, never admin config."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import time
from urllib.parse import urlsplit

from core.config_loader import get_config
from core.no_outbound import assert_outbound_allowed

FILE_ENV = "PRESENCEKIT_MOBILE_RELAY_FILE"
INSTANCE_ENV = "PRESENCEKIT_INSTANCE_ID"
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{16,512}")
_ORIGIN = re.compile(r"https://((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})(?::([1-9][0-9]{0,4}))?/?", re.ASCII)


def managed() -> bool:
    return FILE_ENV in os.environ  # Empty/missing file means revoked, not legacy.


def topic_for(seed: str, instance: str, owner: str, character: str) -> str:
    payload = json.dumps([instance, owner, character], ensure_ascii=False, separators=(",", ":")).encode()
    return "pk-" + hmac.new(bytes.fromhex(seed), payload, hashlib.sha256).hexdigest()[:32]


@dataclass(frozen=True, repr=False)
class Lease:
    base_url: str
    topic: str
    read_token: str
    publish_token: str
    expires_at: int

    def subscription(self, grant):
        now = time.time()
        end = min(self.expires_at, int(grant.expires_at), int(now) + 86400)
        if end <= now:
            return None
        return {"base_url": self.base_url, "topic": self.topic,
                "token": self.read_token, "expires_at": end}


def _origin(raw):
    match = _ORIGIN.fullmatch(raw)
    if not match:
        return None
    host, port = match[1], int(match[2] or 443)
    if (port > 65535 or len(host) > 253
            or host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".onion", ".arpa", ".test"))):
        return None
    return "https://" + host + ("" if port == 443 else f":{port}")


def resolve(owner, character) -> Lease | None:
    """Never fall through to an instance's old shared credentials after opting in."""
    if not managed() or not owner or not character:
        return None
    try:
        path = Path(os.environ[FILE_ENV])
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
                return None
            data = f.read(8193)
        if len(data) > 8192:
            return None
        doc = json.loads(data)
        instance = os.environ.get(INSTANCE_ENV)
        config = get_config()
        configured_owner = str((config.get("scheduler") or {}).get("owner_id") or "").strip()
        if (not instance or doc["instance_id"] != instance or configured_owner != owner
                or doc["owner_id"] != owner or doc["char_id"] != character):
            return None
        origin = _origin(doc["base_url"])
        seed, read, publish, end = (doc[k] for k in ("topic_seed", "read_token", "publish_token", "expires_at"))
        if (not origin or not re.fullmatch(r"[0-9a-f]{64}", seed) or type(end) is not int or end <= time.time()
                or not _TOKEN.fullmatch(read) or not _TOKEN.fullmatch(publish)
                or len({read, publish, seed}) != 3 or config.get("relay_token") in (read, publish)):
            return None
        return Lease(origin, topic_for(seed, instance, owner, character), read, publish, end)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, RuntimeError, AttributeError):
        return None


async def public_addresses(origin):
    """Same public IPv4-only policy for bootstrap and the actual TLS connection."""
    parts = urlsplit(origin)
    assert_outbound_allowed("mobile_relay_dns")
    answers = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
        parts.hostname, parts.port or 443, family=socket.AF_INET, type=socket.SOCK_STREAM), timeout=2)
    addresses = []
    for _, _, _, _, addr in answers:
        ip = ipaddress.IPv4Address(addr[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            return []
        addresses.append(str(ip))
    return addresses
