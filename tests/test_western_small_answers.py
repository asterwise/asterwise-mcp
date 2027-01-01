"""Western tools ask the API for its compact answer where that is the shorter one.

JSON always asks for it. Text asks for it only for events, daily transits and
the composite chart: the other texts already leave out repeats, and the weekly
and monthly layout reads the full answer.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from server import mcp

BIRTH = {"date": "1985-11-12", "time": "06:45", "lat": 19.076, "lon": 72.8777, "timezone": "Asia/Kolkata"}
OTHER = {**BIRTH, "date": "1992-03-08"}
ONE, TWO = {"birth": BIRTH}, {"person1": BIRTH, "person2": OTHER}
SMALL_TEXT, FULL_TEXT = True, False
TOOLS: dict[str, tuple[str, dict[str, Any], bool]] = {
    "asterwise_get_western_natal": ("natal", ONE, FULL_TEXT),
    "asterwise_get_western_transits_daily": ("transits/daily", ONE, SMALL_TEXT),
    "asterwise_get_western_transits_weekly": ("transits/weekly", ONE, FULL_TEXT),
    "asterwise_get_western_transits_monthly": ("transits/monthly", ONE, FULL_TEXT),
    "asterwise_get_western_synastry": ("synastry", TWO, FULL_TEXT),
    "asterwise_get_western_composite": ("composite", TWO, SMALL_TEXT),
    "asterwise_get_western_solar_return": ("solar-return", {**ONE, "year": 2027}, FULL_TEXT),
    "asterwise_get_western_lunar_return": ("lunar-return", ONE, FULL_TEXT),
    "asterwise_get_western_planetary_return": ("planetary-return", {**ONE, "planet": "Saturn"}, FULL_TEXT),
    "asterwise_get_western_secondary_progressions": (
        "progressions/secondary", {**ONE, "target_date": "2027-01-01"}, FULL_TEXT),
    "asterwise_get_western_solar_arc": ("progressions/solar-arc", {**ONE, "target_date": "2027-01-01"}, FULL_TEXT),
    "asterwise_get_western_eclipses": ("eclipses", {"from_date": "2027-01-01", "to_date": "2027-12-31"}, FULL_TEXT),
    "asterwise_get_western_events": ("events", ONE, SMALL_TEXT),
}
EVENTS = json.loads((Path(__file__).parent / "fixtures" / "western_events_full_and_compact.json").read_text("utf-8"))


class Upstream:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.reply, self.calls = reply, []

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        self.calls.append((path, dict(params or {})))
        return self.reply

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.calls.append((path, dict(body)))
        return self.reply


async def _call(tool: str, args: dict[str, Any], reply: dict[str, Any] | None = None):
    upstream = Upstream(reply or {"success": True, "data": {"days": []}})
    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(tool, args, raise_on_error=False)
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None
    return result.content[0].text, upstream.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", sorted(TOOLS))
async def test_the_small_answer_is_asked_for_where_it_is_shorter(tool):
    path, args, small_text = TOOLS[tool]
    said, as_json = await _call(tool, {**args, "response_format": "json"})
    assert len(as_json) == 1, said
    assert as_json[0][0] == f"/v1/western/{path}" and as_json[0][1].get("compact") is True
    _, as_text = await _call(tool, args)
    assert as_text[0][1].get("compact") is (True if small_text else None)


@pytest.mark.asyncio
async def test_a_call_without_a_compact_answer_is_never_asked_for_one():
    _, calls = await _call("asterwise_get_western_daily_factors", {**ONE, "response_format": "json"})
    assert "compact" not in calls[0][1]


@pytest.mark.asyncio
async def test_events_text_keeps_every_event_and_says_how_to_read_it():
    small, _ = await _call("asterwise_get_western_events", ONE, EVENTS["compact"])
    full, _ = await _call("asterwise_get_western_events", ONE, EVENTS["full"])
    assert "left out of a row is the one under Defaults" in small and "explained under Rules" in small
    assert len(small) < len(full) / 2
    assert len(EVENTS["compact"]["data"]["events"]) == len(EVENTS["full"]["data"]["events"]) > 20
    # Both texts round the same times, so the small one must show each of them as often.
    times = re.findall(r"Time Local\**: (\d{4}-\d\d-\d\d \d\d:\d\d)", full)
    assert len(times) == len(EVENTS["full"]["data"]["events"])
    assert re.findall(r"Time Local\**: (\d{4}-\d\d-\d\d \d\d:\d\d)", small) == times
    for old, new in zip(EVENTS["full"]["data"]["events"], EVENTS["compact"]["data"]["events"], strict=True):
        if old["kind"] == "aspect_exact":
            row = f"Natal Point: {old['detail']['natal_point']}; Aspect: {old['detail']['aspect']}"
            assert row in small
            assert new["planet"] == old["planet"] and new.get("verdict") == old["verdict"]
    for rule in {e["verdict_rule"] for e in EVENTS["full"]["data"]["events"] if e["verdict_rule"]}:
        assert rule in small


@pytest.mark.asyncio
async def test_a_full_answer_gets_no_reading_note():
    text, _ = await _call("asterwise_get_western_events", ONE, EVENTS["full"])
    assert "under Defaults" not in text
