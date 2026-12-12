"""Managed relay transport. Pin this request to pre-checked IPs, preserving TLS host/SNI."""
from __future__ import annotations

import asyncio
import socket
from urllib.parse import urlsplit

import aiohttp

from core import mobile_relay
from core.no_outbound import assert_outbound_allowed


class _Resolver(aiohttp.abc.AbstractResolver):
    def __init__(self, host, addresses):
        self.host, self.addresses = host, addresses

    async def resolve(self, host, port=0, family=socket.AF_INET):
        if host != self.host:
            raise OSError("relay origin changed")
        return [{"hostname": host, "host": address, "port": port, "family": socket.AF_INET,
                 "proto": socket.IPPROTO_TCP, "flags": socket.AI_NUMERICHOST}
                for address in self.addresses]

    async def close(self):
        pass


async def post(lease, signal, addresses, timeout):
    assert_outbound_allowed("mobile_relay_publish")
    resolver = _Resolver(urlsplit(lease.base_url).hostname, addresses)
    connector = aiohttp.TCPConnector(resolver=resolver, family=socket.AF_INET, use_dns_cache=False)
    async with aiohttp.ClientSession(connector=connector, trust_env=False,
                                     timeout=aiohttp.ClientTimeout(total=timeout)) as client:
        async with client.post(
            f"{lease.base_url}/{lease.topic}", json=signal, allow_redirects=False,
            headers={"Authorization": "Bearer " + lease.publish_token},
        ) as response:
            return response.status


async def send(lease, item, signal, timeout):
    try:
        addresses = await mobile_relay.public_addresses(lease.base_url)
        if not addresses or mobile_relay.resolve(item.get("user_id"), item.get("char_id")) != lease:
            return 403  # No post on revocation, rotation or a private/mixed DNS answer.
        return await post(lease, signal, addresses, timeout)
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
        return 503
