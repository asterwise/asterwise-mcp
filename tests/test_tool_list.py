"""tools/list is shorter than the tools themselves; calls behave as before."""
from __future__ import annotations

from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from server import mcp
from tool_list import without_null_unions

BIRTH = {"date": "1990-05-15", "time": "14:30", "lat": 28.6139, "lon": 77.209, "timezone": "Asia/Kolkata"}


class Upstream:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        self.calls.append((path, params))
        return {"success": True, "data": {"ok": 1}}

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.calls.append((path, dict(body)))
        return {"success": True, "data": {"ok": 1}}


async def _call(name: str, args: dict[str, Any]):
    upstream = Upstream()
    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            return await c.call_tool_mcp(name, args), upstream.calls
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None


def test_a_null_union_reads_as_its_own_type_at_every_depth():
    schema = {
        "type": "object",
        "properties": {
            "day": {"anyOf": [{"type": "string", "pattern": "x"}, {"type": "null"}], "default": None, "description": "Day."},
            "people": {
                "anyOf": [{"type": "array", "items": {"properties": {
                    "label": {"anyOf": [{"type": "null"}, {"type": "string"}], "default": None}}}}, {"type": "null"}],
                "default": None,
            },
            "either": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
            "must_say_null": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        },
        "required": ["must_say_null"],
    }
    before = repr(schema)
    slim = without_null_unions(schema)["properties"]
    assert slim["day"] == {"type": "string", "pattern": "x", "description": "Day."}
    assert slim["people"] == {"type": "array", "items": {"properties": {"label": {"type": "string"}}}}
    assert slim["either"] == schema["properties"]["either"]
    assert slim["must_say_null"] == schema["properties"]["must_say_null"]
    assert repr(schema) == before  # the tool keeps its own schema


async def test_the_list_only_loses_empty_parts():
    listed = {t.name: t for t in await mcp.list_tools()}
    own = {t.name: t for t in await mcp.list_tools(run_middleware=False)}
    assert listed.keys() == own.keys() and len(own) == 120
    for name, tool in own.items():
        seen = listed[name]
        assert tool.output_schema["properties"] == {"result": {"type": "string"}}, name  # nothing worth sending
        assert seen.output_schema is None
        assert seen.parameters["properties"].keys() == tool.parameters["properties"].keys(), name
        assert seen.parameters.get("required") == tool.parameters.get("required"), name
        assert (seen.title, seen.description, seen.annotations) == (tool.title, tool.description, tool.annotations)
        assert "'null'" not in repr(seen.parameters), name


async def test_answers_still_carry_structured_content():
    # A client that listed the tools before 2026-12-25 knows the old outputSchema
    # and may refuse an answer without the matching structuredContent.
    result, _ = await _call("asterwise_get_natal_chart", {"birth": BIRTH})
    assert not result.isError
    assert result.structuredContent == {"result": result.content[0].text}


@pytest.mark.parametrize("extra", [{}, {"from_date": None, "to_date": None}])
async def test_null_and_left_out_mean_the_same(extra):
    result, calls = await _call("asterwise_get_dasha", {"birth": {**BIRTH, "time": None} if extra else {k: v for k, v in BIRTH.items() if k != "time"}, **extra})
    assert not result.isError, result.content
    body = calls[0][1]
    assert "time" not in body and "from_date" not in body and "to_date" not in body


async def test_wrong_input_is_still_refused():
    result, calls = await _call("asterwise_get_natal_chart", {"birth": {**BIRTH, "date": "15/05/1990"}})
    assert result.isError and calls == []
