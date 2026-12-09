"""The two dream symbol tools promise only what GET /v1/dreams/symbols(/symbol) does.

Until 2026-12-09 they described a 500-symbol database with a vedic_source
field; the API now serves a larger database with traditional_meaning,
aliases, vedic_in_texts and traditions_agree='not_comparable', and the list
endpoint takes search, filters and paging.
"""
from __future__ import annotations

from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from runtime import FULL_TOOL_DESCRIPTIONS
from server import mcp

LIST, ONE = "asterwise_get_dream_symbols", "asterwise_get_dream_symbol"


class RecordingUpstream:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        self.calls.append(("GET", path, params))
        return {"success": True, "data": {"total": 0, "matched": 0, "symbols": []}}

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.calls.append(("POST", path, dict(body)))
        return {"success": True, "data": {}}


async def _call(name: str, args: dict[str, Any]):
    upstream = RecordingUpstream()
    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(name, args, raise_on_error=False)
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None
    return result, upstream


async def test_list_without_filters_sends_no_query():
    result, upstream = await _call(LIST, {})
    assert not result.is_error, result
    assert upstream.calls == [("GET", "/v1/dreams/symbols", None)]


async def test_list_passes_every_filter_through():
    args = {
        "category": "animals", "q": "snake", "archetype": "shadow", "tone": "warning",
        "letter": "s", "limit": 20, "offset": 40,
    }
    result, upstream = await _call(LIST, args)
    assert not result.is_error, result
    assert upstream.calls == [("GET", "/v1/dreams/symbols", args)]


@pytest.mark.parametrize("args", [
    {"archetype": "Shadow"},
    {"tone": "happy"},
    {"letter": "ab"},
    {"letter": "1"},
    {"limit": 0},
    {"limit": 501},
    {"offset": -1},
    {"q": ""},
])
async def test_list_refuses_values_the_api_rejects(args):
    result, upstream = await _call(LIST, args)
    assert result.is_error
    assert upstream.calls == []


def test_descriptions_match_the_api_fields():
    for name in (LIST, ONE):
        text = FULL_TOOL_DESCRIPTIONS[name]
        assert "500" not in text.replace("1-500", ""), name
        assert "vedic_source" not in text, name
        assert "not_comparable" in text, name
    listing = FULL_TOOL_DESCRIPTIONS[LIST]
    for field in ("traditional_meaning", "aliases", "vedic_in_texts", "jungian_archetype_id", "next_offset"):
        assert field in listing, field
