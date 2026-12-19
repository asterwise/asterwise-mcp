"""Changes from the second OpenAI app scan (2026-12-20).

- asterwise_get_special_ascendants became asterwise_get_atmakaraka_ishta_devata:
  "special ascendants" did not describe what the tool returns. The old name
  still answers for 30 days but is not listed.
- asterwise_get_numerology_compatibility asked for two names it never used.
  The names are now optional and are never sent on.
"""

from __future__ import annotations

import asyncio

from fastmcp import Client

from server import RENAMED_TOOLS, mcp
from tests.test_all_tools_contract import FakeUpstream, _call, _text

BIRTH = {"date": "1990-06-15", "time": "14:30", "lat": 19.076, "lon": 72.8777, "timezone": "Asia/Kolkata"}


def _listed() -> dict:
    async def _load():
        async with Client(mcp) as c:
            return {t.name: t for t in await c.list_tools()}
    return asyncio.run(_load())


def test_old_names_are_hidden_and_new_names_exist():
    tools = _listed()
    for old, new in RENAMED_TOOLS.items():
        assert old not in tools
        assert new in tools


def test_old_name_still_runs_the_renamed_tool():
    upstream = FakeUpstream("ok")
    result = asyncio.run(_call("asterwise_get_special_ascendants", {"birth": BIRTH}, upstream))
    assert not result.is_error, _text(result)
    assert [path for _, path in upstream.calls] == ["/v1/astro/atmakaraka", "/v1/astro/ishta-devta"]


class _BodyRecorder(FakeUpstream):
    def __init__(self) -> None:
        super().__init__("ok")
        self.bodies: list[dict] = []

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.bodies.append(body)
        return await super().post(path, api_key, body, timeout=timeout)


def test_numerology_compatibility_needs_only_the_two_dates():
    schema = _listed()["asterwise_get_numerology_compatibility"].inputSchema
    assert sorted(schema["required"]) == ["person1_date", "person2_date"]


def test_numerology_compatibility_never_sends_names():
    dates = {"person1_date": "1990-06-15", "person2_date": "1992-02-20"}
    for args in (dates, {**dates, "person1_name": "Asha Rao", "person2_name": "Ravi Rao"}):
        upstream = _BodyRecorder()
        result = asyncio.run(_call("asterwise_get_numerology_compatibility", args, upstream))
        assert not result.is_error, _text(result)
        (body,) = upstream.bodies
        assert body["person1_date"] == "1990-06-15" and body["person2_date"] == "1992-02-20"
        assert "Rao" not in str(body)
