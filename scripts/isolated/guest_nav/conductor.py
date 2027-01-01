"""Serve only the local written practice queue using Sohbat's production rules."""

import os
from urllib.parse import urlsplit

import anyio
from redis.asyncio import Redis

from sohbat_common.bus import REDIS_SOCKET_TIMEOUT, RedisBus
from sohbat_common.coreclient import CoreClient
from sohbat_conductor.api import HttpApiClient
from sohbat_conductor.settings import Settings
from sohbat_conductor.worker import run_worker


async def serve():
    api = os.environ["SOHBAT_LOCAL_API"]
    bus = os.environ["SOHBAT_LOCAL_BUS"]
    issuer = os.environ["SOHBAT_LOCAL_ISSUER"]
    assert api == "http://127.0.0.1:25585"
    assert issuer == f"http://127.0.0.1:{urlsplit(issuer).port}"
    assert bus == "redis://127.0.0.1:25581/1"
    client = CoreClient(
        api_url=api, token_url=issuer + "/oauth/token", client_id="sohbat-api",
        client_secret=os.environ.pop("SOHBAT_LOCAL_CLIENT"), timeout=10.0,
        user_agent="sohbat-conductor",
    )
    settings = Settings(env="test", ai_enabled=False, speech_enabled=False, probe_selector="rules")
    async with Redis.from_url(bus, socket_timeout=REDIS_SOCKET_TIMEOUT) as redis:
        await run_worker(settings, api=HttpApiClient(client), bus=RedisBus(redis), ai=None, stop=anyio.Event())


if __name__ == "__main__":
    anyio.run(serve)
