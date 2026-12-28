"""Answers fit in one chat tool result, and nothing is lost to make them fit.

Claude.ai and Claude Desktop take about 150,000 characters of one tool
result. Before 2026-12-16 the dream symbol list (all 2,488 symbols, ~3.4 MB),
deep dasha trees (up to ~35 MB) and a month of panchanga (~180 KB) went past
it. Now: big lists come in pages, deep dashas in a date range the answer
names, the month in a tighter layout with every field; anything still too
big is refused with its size and how to ask for less.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from models import ResponseFormat
from readable import cut, to_the_minute
from runtime import (
    structured_markdown,
    FULL_TOOL_DESCRIPTIONS,
    RESULT_CHAR_BUDGET,
    format_tool_result,
)
from server import mcp
from tools.dasha import DEFAULT_SPAN_DAYS, _dasha_tree_md, _slim_dasha, default_range

BIRTH = {"date": "1990-05-15", "time": "14:30", "lat": 28.6139, "lon": 77.209, "timezone": "Asia/Kolkata"}
PLANETS = ["Rahu", "Jupiter", "Saturn", "Mercury", "Ketu", "Venus", "Sun", "Moon", "Mars"]


class Upstream:
    """Records every call and answers with ``reply`` (a dict, or a function of the call)."""

    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    def _answer(self, path, payload):
        return self.reply(path, payload) if callable(self.reply) else self.reply

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        self.calls.append(("GET", path, params))
        return self._answer(path, params)

    async def post(self, path, api_key, body, *, timeout=20.0):
        self.calls.append(("POST", path, dict(body)))
        return self._answer(path, body)


async def _call(name: str, args: dict[str, Any], reply: Any = None):
    upstream = Upstream(reply if reply is not None else {"success": True, "data": {}})
    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(name, args, raise_on_error=False)
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None
    text = "".join(getattr(part, "text", "") for part in result.content)
    return result, upstream, text


def _tree(levels: int, depth: int = 1) -> list[dict[str, Any]]:
    return [
        {
            "planet": p, "start_date": "01/01/2000", "end_date": "01/01/2010",
            "start_jd": 2451544.5, "end_jd": 2455197.5,
            "sub": _tree(levels, depth + 1) if depth < levels else None,
        }
        for p in PLANETS
    ]


# ---- date ranges for deep dashas


def test_levels_one_and_two_are_sent_as_asked():
    for levels in (1, 2):
        assert default_range(levels, None, None) == (None, None, None)
        assert default_range(levels, "2030-01-01", None) == ("2030-01-01", None, None)


def test_both_dates_are_sent_as_asked():
    assert default_range(5, "2030-01-01", "2030-02-01") == ("2030-01-01", "2030-02-01", None)


@pytest.mark.parametrize("levels", [3, 4, 5])
def test_deep_levels_without_dates_start_today(levels):
    today = date(2026, 12, 16)
    start, end, note = default_range(levels, None, None, today=today)
    assert start == "2026-12-16"
    assert (date.fromisoformat(end) - today).days == DEFAULT_SPAN_DAYS[levels]
    assert note["from_date"] == start and note["to_date"] == end
    assert "from_date and to_date" in note["note"]


def test_one_date_gets_the_other_end():
    day = date(2040, 3, 1)
    start, end, _ = default_range(4, "2040-03-01", None)
    assert start == "2040-03-01" and end == (day + timedelta(days=DEFAULT_SPAN_DAYS[4])).isoformat()
    start, end, _ = default_range(5, None, "2040-03-01")
    assert end == "2040-03-01" and start == (day - timedelta(days=DEFAULT_SPAN_DAYS[5])).isoformat()


def test_range_at_the_end_of_the_calendar_does_not_crash():
    assert default_range(3, "9999-01-01", None)[1] == "9999-12-31"
    assert default_range(3, None, "0001-06-01")[0] == "0001-01-01"


async def test_vimshottari_tool_sends_the_range_and_names_it():
    # The fake upstream ignores the dates, so it answers with a small tree.
    reply = {"success": True, "data": {"periods": _tree(3), "interpretation": {}}}
    for fmt in ("markdown", "json"):
        result, up, text = await _call(
            "asterwise_get_dasha", {"birth": BIRTH, "levels": 4, "response_format": fmt}, reply
        )
        assert not result.is_error, text
        body = up.calls[0][2]
        assert body["from_date"] and body["to_date"]
        assert "from_date and to_date" in text  # the note is in the answer


async def test_vimshottari_two_levels_send_no_range():
    reply = {"success": True, "data": {"periods": _tree(2), "interpretation": {}}}
    result, up, text = await _call("asterwise_get_dasha", {"birth": BIRTH}, reply)
    assert not result.is_error, text
    assert "from_date" not in up.calls[0][2] and "to_date" not in up.calls[0][2]
    assert "date_range" not in text


async def test_ashtottari_passes_dates_through():
    reply = {"success": True, "data": {"periods": {"root": []}}}
    result, up, _ = await _call(
        "asterwise_get_ashtottari_dasha",
        {"birth": BIRTH, "levels": 2, "from_date": "2030-01-01", "to_date": "2031-01-01"}, reply,
    )
    assert not result.is_error
    assert up.calls[0][2]["from_date"] == "2030-01-01" and up.calls[0][2]["to_date"] == "2031-01-01"
    result, up, text = await _call("asterwise_get_ashtottari_dasha", {"birth": BIRTH, "levels": 5}, reply)
    assert not result.is_error, text
    assert up.calls[0][2]["from_date"] and up.calls[0][2]["to_date"]


async def test_too_big_answer_is_refused_with_its_size_and_the_way_out():
    # Nine Mahadashas at five levels is 66,429 periods: far over the budget.
    reply = {"success": True, "data": {"periods": _tree(5), "interpretation": {}}}
    result, _, text = await _call(
        "asterwise_get_dasha",
        {"birth": BIRTH, "levels": 5, "from_date": "1990-01-01", "to_date": "2100-01-01"}, reply,
    )
    assert result.is_error
    assert re.search(r"would be [\d,]+ characters", text)
    assert "shorter from_date/to_date range" in text


# ---- markdown shows every level


def test_markdown_tree_shows_every_level_asked_for():
    for levels in (1, 2, 3, 4):
        payload = {"success": True, "data": {"periods": _tree(levels)}}
        md = format_tool_result(_slim_dasha(payload), ResponseFormat.MARKDOWN, _dasha_tree_md)
        deepest = "  " * (levels - 1) + "- "
        assert sum(1 for line in md.splitlines() if line.startswith(deepest) and not line.startswith(deepest + " ")) >= 9 ** levels
        assert len(re.findall(r"→", md)) == sum(9 ** k for k in range(1, levels + 1))


def test_markdown_shows_the_balance_at_birth():
    periods = _tree(1)
    periods[0].update({"balance_years": 3.41, "dasha_start_date": "02/11/1986"})
    md = _dasha_tree_md({"data": {"periods": periods}})
    assert "balance at birth: 3.41 years" in md
    assert "Mahadasha began 1986-11-02" in md


# ---- dream symbols in pages


async def test_dream_list_comes_in_pages_of_fifty():
    result, up, _ = await _call("asterwise_get_dream_symbols", {})
    assert not result.is_error
    assert up.calls == [("GET", "/v1/dreams/symbols", {"limit": 50})]


async def test_dream_list_refuses_pages_too_big_for_a_chat():
    result, up, _ = await _call("asterwise_get_dream_symbols", {"limit": 51})
    assert result.is_error and up.calls == []


# ---- crystals without body-health claims


CRYSTAL = {
    "slug": "amethyst", "name": "Amethyst",
    "healing_physical": "Helps with headaches.",
    "healing_emotional": "Calm.", "healing_spiritual": "Intuition.",
    "health_note": "As per traditional belief.",
}


@pytest.mark.parametrize(
    "tool, args",
    [
        ("asterwise_get_crystals", {}),
        ("asterwise_get_crystal", {"name": "amethyst"}),
        ("asterwise_get_crystal_by_planet", {"planet": "saturn"}),
        ("asterwise_get_crystal_recommendations", {"chakra": "crown"}),
        ("asterwise_get_crystal_recommendations_natal", {"birth": BIRTH}),
    ],
)
@pytest.mark.parametrize("fmt", ["markdown", "json"])
async def test_crystal_tools_leave_out_body_health_claims(tool, args, fmt):
    reply = {"success": True, "data": {"crystals": [CRYSTAL], "top": {"crystal": CRYSTAL}}}
    result, _, text = await _call(tool, {**args, "response_format": fmt}, reply)
    assert not result.is_error, text
    assert "headaches" not in text and "healing_physical" not in text.lower().replace(" ", "_")
    assert "Calm." in text and "Intuition." in text


def test_crystal_descriptions_promise_no_physical_healing():
    for name, text in FULL_TOOL_DESCRIPTIONS.items():
        if "crystal" in name:
            assert "healing_physical" not in text, name
            assert "physical/" not in text, name


# ---- panchanga month


DAY = {
    "date": "2026-12-01",
    "tithi": {"name": "Ashtami", "number": 23, "end_time": "2026-12-01T17:44:21Z"},
    "rahu_kaal": {"start": "14:47", "end": "16:05"},
    "masa": {"amanta": {"name": "Kartika", "is_adhik": False}, "is_kshaya": False},
    "tithis": [{"name": "Ashtami", "start": "00:12", "at_sunrise": True}, {"name": "Navami", "start": "23:14"}],
    "bhadra": [],
    "sunrise": "06:56",
}


def _leaves(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _leaves(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _leaves(v)
    else:
        yield obj


def test_calendar_rows_keep_every_field():
    month = {"success": True, "data": {"year": 2026, "month": 12, "days": [DAY, {**DAY, "date": "2026-12-02"}]}}
    md = structured_markdown("Panchanga calendar 2026-12", month)
    for value in _leaves({**DAY, "tithi": {**DAY["tithi"], "end_time": "2026-12-01 17:44 UTC"}}):
        shown = ("Yes" if value else "No") if isinstance(value, bool) else value
        assert str(shown) in md, value
    for label in ("Tithi", "Rahu Kaal", "Masa", "Amanta", "Is Adhik", "Tithis", "Bhadra", "At Sunrise"):
        assert label in md, label
    assert "2026-12-01" in md and "2026-12-02" in md


async def test_calendar_month_fits_in_both_formats():
    days = [{**DAY, "date": f"2026-12-{d:02d}"} for d in range(1, 32)]
    big = [{**day, "tithis": day["tithis"] * 20} for day in days]  # ~ a heavy real month
    reply = {"success": True, "data": {"year": 2026, "month": 12, "days": big}}
    cal = {"year": 2026, "month": 12, "lat": 28.6, "lon": 77.2}
    for fmt in ("markdown", "json"):
        result, _, text = await _call("asterwise_get_panchanga_calendar", {"calendar": {**cal, "response_format": fmt}}, reply)
        assert not result.is_error, text[:300]
        assert len(text) <= RESULT_CHAR_BUDGET


# ---- JSON that would not fit indented


def test_json_drops_indentation_only_when_it_would_not_fit():
    small = {"data": {"a": [1, 2, 3]}}
    assert "\n" in format_tool_result(small, ResponseFormat.JSON, lambda d: "")
    rows = [{"name": f"row {i}", "values": list(range(10)), "flag": True} for i in range(2500)]
    big = {"data": {"rows": rows}}
    text = format_tool_result(big, ResponseFormat.JSON, lambda d: "")
    assert "\n" not in text
    assert json.loads(text) == big  # same data, nothing dropped


# ---- tarot wording


def test_no_tarot_deck_brand_in_descriptions_or_instructions():
    assert all("Rider" not in text for text in FULL_TOOL_DESCRIPTIONS.values())
    assert "Rider" not in (mcp.instructions or "")


# ---- Western transit windows (weekly, monthly)
# 2026-12-21: a live month for an ordinary chart was 458,842 characters of
# markdown and 258,152 of compact JSON. One line per planet per day now.

from tools.western import transit_window_md  # noqa: E402

_NATAL = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"]
_TYPES = ["conjunction", "sextile", "square", "trine", "opposition", "quincunx"]


def _aspect(tp: str, i: int) -> dict[str, Any]:
    return {
        "transit_planet": tp, "transit_planet_id": tp.lower(),
        "natal_planet": _NATAL[i % 10], "natal_planet_id": _NATAL[i % 10].lower(),
        "type": _TYPES[i % 6], "exact_angle": 90.1234 + i, "orb": round(0.1 + i / 100, 4),
        "is_applying": i % 2 == 0, "exact_at": f"2027-01-{(i % 28) + 1:02d}T06:21:{i % 60:02d}Z",
        "days_to_exact": round(i / 7 - 2, 3),
    }


def _window(days: int, aspects_per_planet: int) -> dict[str, Any]:
    out = []
    for d in range(days):
        planets = []
        for p, name in enumerate(_NATAL):
            asp = [_aspect(name, d * 100 + p * 10 + k) for k in range(aspects_per_planet)]
            planets.append({
                "name": name, "id": name.lower(), "longitude": 100.123456 + d + p,
                "sign": "Taurus", "sign_id": "taurus", "sign_index": 1,
                "degree_in_sign": 10.654321 + p, "is_retrograde": p == 6,
                "aspects_to_natal": asp, "natal_house": (p % 12) + 1,
            })
        out.append({
            "date": (date(2026, 12, 21) + timedelta(days=d)).isoformat(),
            "snapshot_utc": f"{(date(2026, 12, 21) + timedelta(days=d)).isoformat()}T12:00:00Z",
            "transit_planets": planets, "aspects": [a for pl in planets for a in pl["aspects_to_natal"]],
            "total_aspects": sum(len(pl["aspects_to_natal"]) for pl in planets),
            "house_system": "placidus", "birth_time_provided": True,
        })
    return {"success": True, "message": "success", "data": {
        "start_date": out[0]["date"], "end_date": out[-1]["date"], "days": out,
        "peak_aspects": [_aspect("Mars", 7), _aspect("Saturn", 8)],
        "house_system": "placidus", "birth_time_provided": True,
    }}


_IDS = {"id", "sign_id", "sign_index", "transit_planet_id", "natal_planet_id"}


def test_transit_window_markdown_keeps_every_fact_once():
    month = _window(3, 2)
    md = transit_window_md("Monthly transits", month, "active on 10 or more days")
    for day in month["data"]["days"]:
        assert f"### {day['date']} (sky at {to_the_minute(day['snapshot_utc'])}) · {day['total_aspects']} aspects" in md
        for pl in day["transit_planets"]:
            for k, v in pl.items():
                if k not in _IDS and not isinstance(v, (list, bool)):
                    assert cut(v) in md, (k, v)
            for a in pl["aspects_to_natal"]:
                for k in ("type", "natal_planet", "exact_angle", "orb", "exact_at", "days_to_exact"):
                    assert to_the_minute(cut(a[k])) in md, (k, a[k])
                # printed once, not again from day.aspects
                assert md.count(to_the_minute(a["exact_at"]) + " (") >= 1
    assert "Saturn R " in md and "Mars R " not in md
    assert md.count("separating") + md.count("applying") == 3 * 10 * 2 + 2
    assert "- other:" not in md


def test_transit_window_markdown_shows_fields_it_does_not_know():
    month = _window(1, 1)
    month["data"]["days"][0]["transit_planets"][0]["speed"] = 0.9856
    month["data"]["days"][0]["aspects"].append({**_aspect("Pluto", 99), "strength": "strong"})
    md = transit_window_md("Monthly transits", month, "active on 10 or more days")
    assert "speed 0.9856" in md
    assert "- other: Pluto" in md and "strength strong" in md


async def test_monthly_transits_fit_and_too_big_json_comes_as_readable_text():
    heavy = _window(30, 3)  # 900 aspects, over twice a real month
    args = {"birth": {k: BIRTH[k] for k in ("date", "time", "lat", "lon", "timezone")}}
    result, _, text = await _call("asterwise_get_western_transits_monthly", args, heavy)
    assert not result.is_error, text[:300]
    assert len(text) <= RESULT_CHAR_BUDGET
    result, _, text = await _call("asterwise_get_western_transits_monthly", {**args, "response_format": "json"}, heavy)
    assert not result.is_error, text[:300]
    assert text.startswith("The JSON of a whole month is too long for one answer")
    assert "asterwise_get_western_transits_weekly" in text and "## Monthly transits" in text
    assert len(text) <= RESULT_CHAR_BUDGET


async def test_weekly_transits_use_the_same_layout():
    week = _window(7, 2)
    args = {"birth": {k: BIRTH[k] for k in ("date", "time", "lat", "lon", "timezone")}}
    result, _, text = await _call("asterwise_get_western_transits_weekly", args, week)
    assert not result.is_error, text[:300]
    assert "### Peak aspects (active on 4 or more days)" in text
    assert text.count("\n### 2026-12-") == 7
