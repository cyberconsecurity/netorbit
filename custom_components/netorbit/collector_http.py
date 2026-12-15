"""Bounded JSON responses for opt-in infrastructure collectors."""

import json
from typing import Any

import aiohttp


async def bounded_json(response: aiohttp.ClientResponse, limit: int = 2 * 1024 * 1024) -> Any:
    contents = bytearray()
    async for block in response.content.iter_chunked(64 * 1024):
        contents.extend(block)
        if len(contents) > limit:
            return None
    return json.loads(contents)
