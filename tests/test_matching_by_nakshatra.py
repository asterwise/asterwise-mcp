"""The matching tools take a person as birth details or as a nakshatra and pada."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastmcp import Client
from pydantic import TypeAdapter

import server
from input_shapes import tidy_arguments
from models import BirthData, MatchPerson, NakshatraPerson
from tools.matchmaking import _ashtakoota_md, _how_given, _porutham_md

TOOLS = ["asterwise_get_compatibility", "asterwise_get_dashakoot", "asterwise_get_porutham", "asterwise_get_thirumana_porutham"]
BIRTH = {"date": "1985-11-12", "time": "06:45", "lat": 19.07, "lon": 72.87}
STAR = {"nakshatra": "Rohini", "nakshatra_pada": 3}
ANSWERS = Path(__file__).parent / "fixtures" / "api_answers"


async def _call(monkeypatch, tool: str, arguments: dict) -> tuple[str, list]:
    monkeypatch.setenv("ASTERWISE_API_KEY", "aw_test_key")
    recorded = ANSWERS / f"{tool}.json"
    answer = json.loads(recorded.read_text(encoding="utf-8")) if recorded.exists() else {}
    api = MagicMock(post=AsyncMock(return_value=answer))
    with patch("tools.matchmaking.get_client", return_value=api):
        async with Client(server.mcp) as client:
            result = await client.call_tool(tool, arguments, raise_on_error=False)
    return result.content[0].text, [call.args[2] for call in api.post.call_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", TOOLS)
async def test_one_person_or_both_can_be_given_by_nakshatra(monkeypatch, tool):
    sent = {"name": "Chart", "nakshatra": "Rohini", "nakshatra_pada": 3}
    text, (body,) = await _call(monkeypatch, tool, {"person1": BIRTH, "person2": STAR})
    assert body["person1"]["date"] == "1985-11-12" and body["person2"] == sent
    assert "- **Person 2**: given by nakshatra (Rohini, pada 3), without birth details" in text and "**Person 1**:" not in text
    _, (body,) = await _call(monkeypatch, tool, {"person1": STAR, "person2": json.dumps(STAR)})
    assert body == {"person1": sent, "person2": sent}


@pytest.mark.asyncio
@pytest.mark.parametrize(("person", "says", "never"), [
    ({"nakshatra": "Rohini"}, "person2.nakshatra_pada is missing: it takes the quarter of the nakshatra, 1 to 4.", "date"),
    ({"nakshatra": "Rohini", "nakshatra_pada": 5}, "person2.nakshatra_pada: '5' is out of range; it must be at most 4.", "date"),
    ({"date": "1985-11-12"}, "person2.lat is missing.", "nakshatra"),
    ({}, "person2.date is missing", "nakshatra"),
    ({**BIRTH, "date": None, "nakshatra": None, "nakshatra_pada": None}, "- person2.date is empty: it takes a date as YYYY-MM-DD", "nakshatra"),
    ({**{k: v for k, v in BIRTH.items() if k != "date"}, "nakshatra": None, "nakshatra_pada": None}, "- person2.date is missing", "nakshatra"),
    ({**BIRTH, **STAR}, "- person2: give the birth details (date, time, lat, lon, timezone, ayanamsa) or nakshatra and nakshatra_pada, not both.", "is not an input"),
    ({**STAR, "ayanamsa": "lahiri"}, "timezone, ayanamsa) or nakshatra and nakshatra_pada, not both.", "is not an input"),
    ("Rohini 3", "- person2: give named fields: date, time, lat, lon, timezone or nakshatra and nakshatra_pada.", "BirthData"),
    (["Rohini", 3], "- person2: give named fields: date, time, lat, lon, timezone or nakshatra and nakshatra_pada.", "BirthData"),
    ({"date": "1985-11-12", **STAR}, "- person2: give the birth details", "is missing"),
    ({**STAR, "timezone": "Asia/Kolkata"}, "- person2: give the birth details", "is not an input"),
    ({**BIRTH, "city": "Mumbai"}, "person2.city is not an input of this tool.", "not both"),
])
async def test_an_error_names_what_to_change(monkeypatch, person, says, never):
    text, calls = await _call(monkeypatch, TOOLS[0], {"person1": BIRTH, "person2": person})
    assert calls == [] and says in text and never not in text
    assert "birth_details" not in text and "by_nakshatra" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize(("person", "sent"), [
    ({**STAR, "date": None, "time": None, "lat": None, "lon": None, "timezone": None, "ayanamsa": None}, {"name": "Chart", **STAR}),
    ({**BIRTH, "nakshatra": None, "nakshatra_pada": None}, None),
])
async def test_the_way_that_is_not_used_may_be_sent_empty(monkeypatch, person, sent):
    text, (body,) = await _call(monkeypatch, TOOLS[0], {"person1": BIRTH, "person2": person})
    assert body["person2"] == (sent or body["person1"]) and "not both" not in text


@pytest.mark.asyncio
async def test_a_text_as_a_person_is_answered_in_plain_words_where_only_birth_details_work(monkeypatch):
    text, calls = await _call(monkeypatch, "asterwise_get_papasamyam", {"person1": BIRTH, "person2": "Rohini 3"})
    assert calls == [] and "- person2: give named fields: date, time, lat, lon, timezone." in text and "BirthData" not in text


@pytest.mark.asyncio
async def test_a_text_in_place_of_named_fields_is_told_every_field_that_the_tool_needs(monkeypatch):
    """Followed to the letter, the message leads to a call that runs: no needed field is left out, none is invented."""
    checked = set()
    for tool in await server.mcp.list_tools():
        defs = tool.parameters.get("$defs", {})
        for name, prop in tool.parameters["properties"].items():
            ways = [defs[p["$ref"].rsplit("/", 1)[-1]] if "$ref" in p else p for p in (prop, *prop.get("anyOf", ()))]
            ways = [w for w in ways if w.get("properties")]
            if not ways:
                continue
            text, calls = await _call(monkeypatch, tool.name, {name: "January 2027, Delhi"})
            line = next(x for x in text.splitlines() if x.startswith(f"- {name}: "))
            named = re.findall(r"[a-z_]+", line.split("give named fields: ")[1].replace(" or ", ", ").replace(" and ", ", "))
            assert calls == [] and not set(named) - {f for w in ways for f in w["properties"]}, (tool.name, line)
            assert all(set(w.get("required", ())) <= set(named) for w in ways), (tool.name, line)
            checked.add(name)
    assert {"calendar", "prashna", "person1", "person2"} <= checked, checked


@pytest.mark.parametrize("level", [{"word": "Good"}, ["Good"], 7])
def test_a_level_in_another_shape_is_still_shown(level):
    shown = _porutham_md({"data": {"total_passed": 7, "total_poruthams": 10, "compatibility_level": level}}, [])
    assert "- **Passed**: 7 of 10\n" in shown and "Compatibility Level" in shown and str(7 if level == 7 else "Good") in shown


def test_long_names_of_the_place_still_reach_the_person():
    schema = {"properties": {"person1": TypeAdapter(MatchPerson).json_schema()}, "$defs": TypeAdapter(MatchPerson).json_schema()["$defs"]}
    given = {"date": "1985-11-12", "latitude": 19.07, "longitude": 72.87}
    assert tidy_arguments({"person1": given}, schema)["person1"] == {"date": "1985-11-12", "lat": 19.07, "lon": 72.87}


@pytest.mark.asyncio
async def test_the_choice_is_listed_as_any_of():
    async with Client(server.mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    for name in TOOLS:
        for person in ("person1", "person2"):
            listed = tools[name].inputSchema["properties"][person]
            assert "oneOf" not in listed and [o["required"] for o in listed["anyOf"]] == [["date", "lat", "lon"], ["nakshatra", "nakshatra_pada"]]
    assert "anyOf" not in tools["asterwise_get_papasamyam"].inputSchema["properties"]["person1"]  # needs the whole chart


def test_a_person_without_a_birth_time_is_named_near_the_score():
    no_time = BirthData(date="1985-11-12", lat=19.07, lon=72.87)
    lines = _how_given(NakshatraPerson(**STAR), no_time, mangal=True)
    assert len(lines) == 2 and "and the result can change with it" in lines[1]  # Mangal dosha is not checked beside a nakshatra
    assert "the points and the Manglik result can change with it" in _how_given(BirthData(**BIRTH), no_time, mangal=True)[0]
    assert _how_given(BirthData(**BIRTH), BirthData(**BIRTH)) == []
    md = _ashtakoota_md({"data": {"total_score": 20, "birth_time_provided": False, "person1_birth_time_provided": True}}, lines)
    assert md.startswith("## Ashtakoota (Guna Milan)\n\n- **Score**: 20 of 36\n- **Person 1**: given by nakshatra") and "Birth Time Provided" not in md


def test_a_score_that_depends_on_the_exact_degree_is_a_range():
    md = _ashtakoota_md({"data": {"total_score": 17.0, "total_score_max": 18.0, "compatibility_level": "Not Recommended"}}, [])
    assert "- **Score**: 17.0 to 18.0 of 36 (Not Recommended). The exact place of the Moon decides" in md
    assert "- **Score**: 17.0 of 36\n" in _ashtakoota_md({"total_score": 17.0, "total_score_max": 17.0})


def test_the_manglik_result_stands_at_the_top():
    mangal = {"person_a_manglik": True, "person_a_cancellations": ["House-specific sign exception (#79 cond 4)"], "person_b_manglik": False,
              "person_b_cancellations": ["Jupiter aspects or conjoins Mars"], "match_status": "mismatch"}
    top, details = _ashtakoota_md({"data": {"total_score": 20, "mangal_compatibility": mangal}}).split("## All details")
    assert "- **Mangal dosha**: one partner is Manglik and the other is not" in top
    assert details.count("so the dosha still counts") == 1 and "**Person 2 Cancellations**: Jupiter aspects or conjoins Mars\n" in details
    not_checked = {"person_a_manglik": None, "person_b_manglik": None, "person_a_cancellations": [], "match_status": "not_checked"}
    assert "- **Mangal dosha**: not checked" in _ashtakoota_md({"data": {"total_score": 20, "mangal_compatibility": not_checked}})


def test_a_match_that_is_ruled_out_says_so_at_the_top():
    answer = {"total_passed": 7, "total_poruthams": 10, "compatibility_level": "Good", "compatibility_level_id": "good", "hard_veto": True}
    md = _porutham_md({"success": True, "message": "success", "data": answer}, [])
    assert md.startswith("## Porutham\n\n- **Passed**: 7 of 10 (Good)\n- **Ruled out by Rajju or Vedha**: yes, whatever the count\n\n## All details\n\n")
    assert "Level" not in md and "Success" not in md
    assert _porutham_md({"message": "x"}, []).startswith("## Porutham\n\n## All details")
