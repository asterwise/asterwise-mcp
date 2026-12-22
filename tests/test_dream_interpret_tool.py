"""asterwise_interpret_dream: finds the symbols a dream text names (POST /v1/dreams/interpret).

The tool only matches words; it must say so, send the dream in a POST body
(never a URL), and refuse out-of-range input before calling the API.
"""
from __future__ import annotations

from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from runtime import FULL_TOOL_DESCRIPTIONS
from server import mcp

TOOL = "asterwise_interpret_dream"
DREAM = "I was walking across a bridge when a snake bit my hand, and then my teeth fell out."


class RecordingUpstream:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        self.calls.append(("GET", path, dict(params or {})))
        return {"success": True, "data": {}}

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.calls.append(("POST", path, dict(body)))
        return {
            "success": True,
            "data": {
                "symbols_found": 1,
                "matches": [{
                    "slug": "snake", "name": "Snake", "matched_words": ["snake"],
                    "word_position": 8, "matching_situations": [],
                    "symbol": {"slug": "snake", "name": "Snake"},
                }],
                "tone_counts": {"transformation": 1},
            },
        }


async def _call(args: dict[str, Any]):
    upstream = RecordingUpstream()
    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(TOOL, args, raise_on_error=False)
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None
    return result, upstream


async def _tool():
    async with Client(mcp) as c:
        return {t.name: t for t in await c.list_tools()}[TOOL]


async def test_posts_the_dream_in_the_body_with_the_default_limit():
    result, upstream = await _call({"text": DREAM, "response_format": "json"})
    assert not result.is_error, result
    assert upstream.calls == [("POST", "/v1/dreams/interpret", {"text": DREAM, "max_symbols": 10})]
    assert "snake" in result.content[0].text


async def test_passes_max_symbols_through():
    _, upstream = await _call({"text": DREAM, "max_symbols": 25})
    assert upstream.calls[0][2]["max_symbols"] == 25


@pytest.mark.parametrize("args", [
    {"text": ""},
    {"text": "x" * 5001},
    {"text": DREAM, "max_symbols": 0},
    {"text": DREAM, "max_symbols": 26},
])
async def test_out_of_range_input_is_refused_before_the_api(args):
    result, upstream = await _call(args)
    assert result.is_error
    assert upstream.calls == []


async def test_schema_carries_the_api_bounds():
    schema = (await _tool()).inputSchema
    assert schema["required"] == ["text"]
    text, limit = schema["properties"]["text"], schema["properties"]["max_symbols"]
    assert (text["minLength"], text["maxLength"]) == (1, 5000)
    assert (limit["minimum"], limit["maximum"], limit["default"]) == (1, 25, 10)
    assert "English" in text["description"]


async def test_annotations_match_the_other_dream_tools():
    tools = {t.name: t for t in await mcp.list_tools()}
    ann = tools[TOOL].annotations
    assert (ann.readOnlyHint, ann.destructiveHint, ann.idempotentHint, ann.openWorldHint) == (
        True, False, True, False,
    )
    # Same hints as the other dream tools; each carries its own title.
    hints = lambda a: a.model_dump(exclude={"title"})  # noqa: E731
    assert hints(ann) == hints(tools["asterwise_get_dream_symbol"].annotations) == hints(tools["asterwise_get_dream_symbols"].annotations)
    assert ann.title == tools[TOOL].title


async def test_description_says_what_it_does_not_do():
    sent = (await _tool()).description
    lead = FULL_TOOL_DESCRIPTIONS[TOOL].split("\n\n", 1)[0]
    for text in (sent, lead):
        assert "does not write a reading" in text
        assert "English only" in text
        assert "not advice" in text
        assert "negation" in text
