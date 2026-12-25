"""The readable dosha answer: every value the API sends is there once, and nothing is claimed that was not checked.

The answers in tests/fixtures/api_answers are real answers of the API code for made-up births.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from dosha_layout import doshas_md
from old_names import without_old_names
from server import mcp

FIXTURES = Path(__file__).parent / "fixtures" / "api_answers"
FILES = sorted(p.stem for p in FIXTURES.glob("asterwise_get_doshas*.json"))
SIGNS = ["Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya", "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena"]
WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def _answer(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _shown(name: str) -> tuple[dict[str, Any], str]:
    answer = without_old_names("asterwise_get_doshas", _answer(name))
    return answer["data"]["doshas"], doshas_md(answer)


def _label(key: str) -> str:
    names = {"kaal_sarp": "Kaal Sarp Dosha", "kaal_amrit": "Kaal Amrit Yoga", "guru_chandal": "Guru Chandal Dosha"}
    return names.get(key, key.replace("_", " ").title())


def _part(md: str, key: str) -> str:
    """The lines about one dosha, without the summary at the top."""
    body = md.split("\n###", 1)[1]
    for piece in re.split(r"\n### |\n- \*\*", "\n###" + body):
        if piece.startswith((f"{_label(key)}:", f"{_label(key)}**")):
            return piece
    return ""


def _words(value: Any, key: str = "") -> list[str]:
    """Every value inside ``value`` the way a reader sees it (fixed ids left out)."""
    if isinstance(value, dict):
        if value and all(str(k).isdigit() for k in value):
            return [k for k, v in value.items() if v]
        return [w for k, v in value.items() for w in _words(v, k)]
    if isinstance(value, list):
        return [w for v in value for w in _words(v, key)]
    if value is None or value == "" or key.endswith(("_id", "_ids")) or key == "sign_index":
        return []
    if key in ("rahu_sign", "ketu_sign"):
        return [SIGNS[value]]
    if key == "vedic_weekday":
        return [WEEKDAYS[value]]
    if isinstance(value, bool):
        return ["yes" if value else "no"]
    if isinstance(value, float):
        return [f"{value:.4f}".rstrip("0").rstrip(".")]
    return [str(value)]


def test_the_answers_cover_every_dosha_as_present():
    present = {k for name in FILES for k, b in _shown(name)[0].items() if b["present"]}
    assert present == set(_shown(FILES[0])[0]) - {"nadi_dosha", "kemadruma_dosha"}


@pytest.mark.parametrize("name", FILES)
def test_every_value_of_every_dosha_is_in_its_own_part(name: str):
    doshas, md = _shown(name)
    checked = 0
    for key, block in doshas.items():
        part = _part(md, key)
        for field, value in block.items():
            if field in ("present", "needs_birth_time"):
                continue
            for word in _words(value, field):
                word = re.sub(r"^H(\d+) hemmed$", r"\1", word)  # shown as "Houses hemmed: 5"
                assert re.search(rf"(?<![\w.]){re.escape(word)}(?![\w])", part), (key, field, word)
                checked += 1
    assert checked > 60


@pytest.mark.parametrize("name", FILES)
def test_no_line_of_a_dosha_is_said_twice(name: str):
    doshas, md = _shown(name)
    for key in doshas:
        lines = [x.strip() for x in _part(md, key).split("\n") if x.strip()]
        assert len(lines) == len(set(lines)), key
        assert sum(x.startswith("- Type:") for x in lines) <= 1, key


def test_kaal_sarp_shows_its_type_once_and_its_signs_by_name():
    doshas, md = _shown("asterwise_get_doshas.kaal_sarp")
    block, part = doshas["kaal_sarp"], _part(md, "kaal_sarp")
    assert part.count(f"Type: {block['types'][0]}") == 1
    assert f"Rahu sign: {SIGNS[block['details']['rahu_sign']]}" in part
    assert f"Rahu house: {block['details']['rahu_house']}" in part


def test_houses_hemmed_are_the_ones_the_api_marks():
    for name in FILES:
        doshas, md = _shown(name)
        flags = doshas["papa_kartari"]["details"].get("per_house_flags")
        if flags:
            hemmed = [k for k, v in flags.items() if v]
            assert f"Houses hemmed: {', '.join(hemmed) or 'none'}" in _part(md, "papa_kartari")


def test_the_factors_of_a_pitru_combination_are_said_once():
    doshas, md = _shown("asterwise_get_doshas.guru_chandal_and_pitru")
    details, part = doshas["pitru_dosha"]["details"], _part(md, "pitru_dosha")
    assert details["factors"] and "- Factors:" not in part
    head = part.split("- Indicators:")[0]
    assert all(head.count(factor) == 1 for factor in details["factors"])


def test_nadi_dosha_is_not_called_absent():
    """It compares two charts: for one chart nobody has checked it."""
    for name in FILES:
        md = _shown(name)[1]
        assert "- **Not checked, because it compares two charts**: Nadi Dosha\n" in md
        absent = [x for x in md.split("\n") if x.startswith("- **Not present**")]
        assert not any("Nadi" in x for x in absent)
        if "### Not present: what was checked" in md:
            assert "Nadi" not in md.split("### Not present: what was checked")[1].split("\n### ")[0]


@pytest.mark.parametrize("name", FILES)
def test_a_missing_birth_time_is_told_at_every_dosha_that_needs_it(name: str):
    doshas, md = _shown(name)
    seen = 0
    for key, block in doshas.items():
        heading = [x for x in md.split("\n") if x.startswith(f"### {_label(key)}:")]
        if block["needs_birth_time"]:
            assert "birth time" in heading[0], key
            seen += 1
        elif heading:
            assert "birth time" not in heading[0], key
    assert bool(seen) == ("no_birth_time" in name)


def test_a_canceled_dosha_does_not_read_as_severe():
    doshas, md = _shown("asterwise_get_doshas")
    assert not doshas["mangal_dosha"]["present"] and doshas["mangal_dosha"]["details"]["severity"]
    part = _part(md, "mangal_dosha")
    assert "- Severity before the cancellation: " in part and "- Severity: " not in part


def test_mars_counted_from_the_moon_is_not_called_the_house_of_the_moon():
    doshas, md = _shown("asterwise_get_doshas")
    house = doshas["mangal_dosha"]["details"]["moon_house"]
    part = _part(md, "mangal_dosha")
    assert f"House of Mars counted from the Moon: {house}\n" in part and "Moon house" not in part


@pytest.mark.parametrize("doshas", [
    None, {}, [], [{"present": True}], "none", {"mangal_dosha": None}, {"mangal_dosha": {"present": None}},
    {"mangal_dosha": {"present": True, "details": "Mars in the 7th"}}, {"mangal_dosha": {"details": {}}},
])
def test_an_unexpected_shape_is_shown_whole_and_nothing_is_called_absent(doshas: Any):
    md = doshas_md({"success": True, "data": {"doshas": doshas, "birth_time_provided": True}, "notice": "Read me."})
    assert "Present**: none" not in md and "Not present" not in md
    assert "Read me." in md and "Birth Time Provided" in md
    if doshas and "Mars" in str(doshas):
        assert "Mars in the 7th" in md
    assert "**Present**: none" not in doshas_md({"data": {"birth_time_provided": True}})


def test_texts_of_an_absent_dosha_and_a_notice_beside_the_data_are_shown():
    answer = _answer("asterwise_get_doshas")
    answer["warnings"] = ["A notice for everybody."]
    absent = next(k for k, b in answer["data"]["doshas"].items() if not b["present"] and k == "guru_chandal")
    answer["data"]["doshas"][absent] |= {"interpretation_summary": "A summary.", "keywords": ["one", "two"], "remedies": ["A remedy."]}
    md = doshas_md(without_old_names("asterwise_get_doshas", answer))
    for text in ("A notice for everybody.", "A summary.", "Keywords: one, two", "A remedy."):
        assert text in md


def test_the_details_may_be_missing_or_null():
    for block in ({"present": True}, {"present": True, "details": {}}):
        assert "- **Present**: New Dosha" in doshas_md({"data": {"doshas": {"new_dosha": block}}})


# --- through the server --------------------------------------------------------------------


class _Upstream:
    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        return copy.deepcopy(self.answer)

    async def post(self, path, api_key, body, *, timeout=20.0):
        return copy.deepcopy(self.answer)


BIRTH = {"date": "1990-01-01", "time": "10:00", "lat": 19.0, "lon": 72.8, "timezone": "Asia/Kolkata"}


def _call(monkeypatch, tool: str, answer: dict[str, Any], arguments: dict[str, Any]) -> str:
    monkeypatch.setattr(client_mod, "_client_singleton", _Upstream(answer))

    async def run() -> str:
        set_request_api_key("aw_test_key_0123456789")
        try:
            async with Client(mcp) as c:
                result = await c.call_tool(tool, arguments)
        finally:
            set_request_api_key(None)
        return result.content[0].text

    return asyncio.run(run())


@pytest.mark.parametrize("name", ["asterwise_get_doshas.kaal_sarp", "asterwise_get_doshas.kaal_sarp_no_birth_time"])
def test_the_tool_answers_in_this_layout_and_json_is_the_api_answer(name: str, monkeypatch):
    answer = _answer(name)
    shown = _call(monkeypatch, "asterwise_get_doshas", answer, {"birth": BIRTH})
    # The server names its own tools where the API names a path.
    assert shown == _shown(name)[1].replace("/v1/astro/matchmaking", "asterwise_get_compatibility")
    code = json.loads(_call(monkeypatch, "asterwise_get_doshas", answer, {"birth": BIRTH, "response_format": "json"}))
    assert set(code["data"]["doshas"]) == set(answer["data"]["doshas"]) and len(code["data"]["doshas"]) == 16


def test_the_compatibility_tool_says_how_rajju_and_vedha_stand(monkeypatch):
    shown = _call(monkeypatch, "asterwise_get_compatibility", _answer("asterwise_get_compatibility"),
                  {"person1": BIRTH, "person2": BIRTH})
    top = shown.split("## Full compatibility payload")[0]
    assert "- **Rajju**: " in top and "- **Vedha**: " in top


def test_the_tamil_panchanga_names_yamagandam_once_with_its_tamil_name(monkeypatch):
    shown = _call(monkeypatch, "asterwise_get_tamil_panchanga", _answer("asterwise_get_tamil_panchanga"),
                  {"date": "2026-12-25", "lat": 13.08, "lon": 80.27, "timezone": "Asia/Kolkata"})
    assert shown.count("Yamagandam (in Tamil: Emagandam)") == 1 and shown.count("Emagandam") == 1
