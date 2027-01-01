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
from dosha_layout import LAGNA, MOON, doshas_md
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
    names = {"kaal_sarp": "Kaal Sarp Dosha", "kaal_amrit": "Kaal Amrit Yoga", "guru_chandal": "Guru Chandal Dosha",
             "gulika": "Gulika in a sensitive house"}
    return names.get(key, key.replace("_", " ").title())


def _part(md: str, key: str) -> str:
    """The lines about one dosha, without the summary at the top."""
    body = md.split("\n###", 1)[1]
    for piece in re.split(r"\n### |\n- \*\*", "\n###" + body):
        if piece.startswith((f"{_label(key)}:", f"{_label(key)}**")):
            return piece
    return ""


TH = ["", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "10th", "11th", "12th"]
YES = {True: "yes", False: "no"}
REASONS = {
    "Ascendant-specific cancellation (Yogakaraka Lagna)": "the Lagna is Karka or Simha",
    "House-specific sign exception (#79 cond 4)": "an exception for its house from the Lagna",
    "Ascendant-specific reduction (Mars as Lagna lord): severity lowered one tier (#79 cond 5)": "so the severity is one step lower",
}


def _reason(text: str) -> str:
    return REASONS.get(text, text)


def _mars(ref: str):
    def said(house: int, d: dict[str, Any]) -> list[str]:
        who = ref if ref == "Venus" else f"the {ref}"
        if not d["per_reference"]:
            return [f"{TH[house]} from {who}"]
        row = next((r for r in d["per_reference"] if r["ref"] == ref), None)
        end = f"severity {row['severity']}; {'canceled' if row['cancelled'] else 'not canceled'}" if row else "which is not a Mangal Dosha house"
        return [f"From {who}: Mars in the {TH[house]} house{';' if row else ','} {end}"]
    return said


def _flanks(who: str):
    def said(value: dict[str, Any], d: dict[str, Any]) -> list[str]:
        return [f"Planets beside {who}: "] * bool(value["twelfth"] or value["second"]) + [
            f"{' and '.join(', '.join(value[k]).rsplit(', ', 1))} in the {n} from it" for k, n in (("twelfth", "12th"), ("second", "2nd")) if value[k]]
    return said


def _hemmed(value: dict[str, bool], d: dict[str, Any]) -> list[str]:
    houses = [TH[int(k)] for k, v in value.items() if v]
    start = "House" if len(houses) == 1 else "Houses"
    return [f"{start} hemmed in by malefics (only the Lagna and the Moon count for the dosha): {'the ' + ' and '.join(', '.join(houses).rsplit(', ', 1)) if houses else 'none'}"]


def _constant(only: Any):
    """A field that has had one value in every answer and tells a reader nothing: it may be left out while it has it."""
    def said(value: Any, d: dict[str, Any]) -> list[str]:
        assert value == only, value
        return []
    return said


def _names(value: list[str], d: dict[str, Any]) -> list[str]:
    return [_reason(v) for v in value]


def _source(value: str, d: dict[str, Any]) -> list[str]:
    assert value == "External"
    return ["Source: later tradition, not the classical texts"]


# What a reader must find for every field the API sends, worked out here on its own.
SAID: dict[str, dict[str, Any]] = {
    "mangal_dosha": {
        "description": lambda v, d: [v.split(" (D1)")[0]],
        "mars_house": _mars("Lagna"), "moon_house": _mars("Moon"), "venus_house": _mars("Venus"),
        "from_moon": lambda v, d: [f"From the Moon: Mars in the {TH[d['moon_house']]} house; severity"] if v else [],
        "from_venus": lambda v, d: [f"From Venus: Mars in the {TH[d['venus_house']]} house; severity"] if v else [],
        "present_by_placement": lambda v, d: ["house; severity"] if v else ["Mars not in Mangal Dosha houses"],
        "reference_points": lambda v, d: [f"From {'the ' * (r != 'Venus')}{r}: Mars" for r in v],
        "per_reference": lambda v, d: [_reason(x) for r in v for x in r["cancelled_by"]],
        "severity": lambda v, d: [f"- Severity: {v}", f"- Severity before the cancellation: {v}"], "cancellations": _names, "notes": _names, "benefic_aspects_not_counted": _names,
        "retrograde_potency": lambda v, d: [f"Mars retrograde: {YES[v]}"] if d["per_reference"] else _constant(False)(v, d),
        "d9_note": lambda v, d: [v],
    },
    "shani_dosha": {
        "natal_afflicted": lambda v, d: [f"Saturn afflicted at birth: {YES[v]}"],
        "natal_saturn_affliction": lambda v, d: [f"Saturn afflicted at birth: {YES[v]}"],
        "affliction_conditions": lambda v, d: [f"What afflicts Saturn: {x}" for x in v],
        "saturn_dignity": lambda v, d: [f"Saturn by sign: { {'own': 'in its own sign', 'neutral': 'in a neutral sign'}.get(v, v) }"],
        "saturn_house": lambda v, d: [f"Saturn in house {v}" if v in (8, 12) else f"Saturn in the {TH[v]} house"],
        "sade_sati_note": lambda v, d: ["it depends on where Saturn is now"],
        "sade_sati_from_natal": lambda v, d: [*_constant(False)(v, d), "Sade Sati: not checked here"],
    },
    "grahan_dosha": {"description": lambda v, d: [v], "method": lambda v, d: ["in the same sign"], "source_tier": _source},
    "shrapit_dosha": {"description": lambda v, d: [v], "source_tier": _source},
    "kaal_sarp": {
        "note": lambda v, d: [v], "method": _constant("sign-enclosure-inclusive"), "source_tier": _source,
        "orientation": lambda v, d: ["from Rahu forward to Ketu"], "type": lambda v, d: [f"Type: {v},"],
        "rahu_sign": lambda v, d: [f"Rahu in {SIGNS[v]}"], "ketu_sign": lambda v, d: [f"Ketu in {SIGNS[v]}"],
        "rahu_house": lambda v, d: [f"Rahu in the {TH[v]} house"],
    },
    "guru_chandal": {
        "description": lambda v, d: [v], "source_tier": _source, "primary_conjunction": _constant(True), "secondary_aspect": _constant(False),
        "with_rahu": lambda v, d: ["same sign as Rahu"] if v else [], "with_ketu": lambda v, d: ["same sign as Ketu"] if v else [],
        "mitigated": lambda v, d: [f"in its own sign: {YES[v]}"],
    },
    "kemadruma_dosha": {
        "description": lambda v, d: [v], "formed": lambda v, d: [] if v else ["Not formed"],
        "cancellations": _names, "planets_with_or_beside_moon": _names, "kendra_from_lagna": _names,
    },
    "papa_kartari": {
        "lagna": lambda v, d: [f"Lagna hemmed in by malefics: {YES[v]}"], "chandra": lambda v, d: [f"Moon hemmed in by malefics: {YES[v]}"],
        "lagna_flanks": _flanks("the Lagna"), "chandra_flanks": _flanks("the Moon"),
        "malefics": lambda v, d: [f"Malefics in this chart: {', '.join(v)}"], "per_house_flags": _hemmed,
        "notes": lambda v, d: [TH[int(re.fullmatch(r"H(\d+) hemmed", x)[1])] for x in v],
    },
    "pitru_dosha": {
        "description": lambda v, d: v.split("; "), "factors": _names, "combinations": _names,
        "combinations_detail": lambda v, d: [w for r in v for w in (*_constant(1)(r["weight"], d), r["verse"], r["description"], *r["factors"])],
        "indicators": lambda v, d: ["which on their own do not make the dosha: " + "; ".join(v)] if v else [],
    },
    "gandmool_dosha": {
        "description": lambda v, d: [v], "nakshatra": lambda v, d: [v], "pada": lambda v, d: [f"Pada: {v}"],
        "deep_gandanta": lambda v, d: [f"(deep gandanta): {YES[v]}"],
    },
    "nadi_dosha": {"note": lambda v, d: ["compares two charts", "asterwise_get_compatibility"]},
    "gulika": {
        "longitude": lambda v, d: [f"{v:.4f}".rstrip("0").rstrip(".") + "°)"], "sign_name": lambda v, d: [f"° {v} ("],
        "sign_index": lambda v, d: [f"° {SIGNS[v]} ("], "house": lambda v, d: [f"Gulika in the {TH[v]} house"],
        "dosha_sensitive": lambda v, d: ["the sensitive ones are the 1st, 5th, 7th, 8th and 9th"],
        "portion_1based": lambda v, d: [f"part {v} of 8"], "period": lambda v, d: [f"of the {v};"],
        "vedic_weekday": lambda v, d: [f"the weekday, counted from sunrise to sunrise, is {WEEKDAYS[v]}"],
    },
}
SAID["kaal_amrit"] = {**SAID["kaal_sarp"], "orientation": lambda v, d: ["from Ketu forward to Rahu"]}


def lost(key: str, block: dict[str, Any], part: str) -> list[tuple[str, str]]:
    """What the API says about a dosha and the page does not."""
    out = []
    details = block["details"]
    for field, value in details.items():
        if value is None or value == [] or field.endswith(("_id", "_ids")):
            continue
        words = SAID[key][field](value, details)
        if field == "severity":  # one of the two lines
            words = words[block["present"] is False:][:1]
        out += [(field, w) for w in words if w not in part]
    summary = (block.get("interpretation_summary") or "").replace("deep_gandanta", "deep gandanta")  # a field name inside the text
    out += [("interpretation_summary", w) for w in summary.split("\n") if w not in part]
    out += [("keywords", w) for w in block.get("keywords") or [] if w not in part]
    out += [("remedies", w) for w in block.get("remedies") or [] if f"- {w}" not in part]
    out += [("types", w) for w in block.get("types") or [] if re.sub(r"[()]| with", "", w).split()[-1] not in part]
    return out


def test_the_answers_cover_every_dosha_as_present():
    present = {k for name in FILES for k, b in _shown(name)[0].items() if b["present"]}
    assert present == set(_shown(FILES[0])[0]) - {"nadi_dosha"}


@pytest.mark.parametrize("name", FILES)
def test_every_value_of_every_dosha_is_in_its_own_part(name: str):
    doshas, md = _shown(name)
    for key, block in doshas.items():
        assert lost(key, block, _part(md, key)) == [], key


@pytest.mark.parametrize("name", FILES)
def test_a_field_or_a_value_the_layout_does_not_know_is_shown(name: str):
    answer = without_old_names("asterwise_get_doshas", _answer(name))
    filled = {k for k, b in answer["data"]["doshas"].items() if b["details"]}
    for change in ({"brand_new": "Read this."}, {"source_tier": "Saravali"}, {"severity": "Read this."}, {"notes": ["Read this."]}):
        for key in filled:
            changed = copy.deepcopy(answer)
            changed["data"]["doshas"][key]["details"] |= change
            assert ("Saravali" if "source_tier" in change else "Read this.") in _part(doshas_md(changed), key), (key, change)
    # A known field with a value of another shape: the plain list of fields shows it.
    for key in filled:
        for field, value in answer["data"]["doshas"][key]["details"].items():
            if value is None or value == [] or field.endswith(("_id", "_ids")):
                continue
            changed = copy.deepcopy(answer)
            changed["data"]["doshas"][key]["details"][field] = {"odd": "Read this."}
            assert "Read this." in _part(doshas_md(changed), key), (key, field)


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
    assert part.count(f"Type: {block['types'][0]}, named after the house of Rahu\n") == 1
    assert f"Rahu in {SIGNS[block['details']['rahu_sign']]}, Ketu in " in part


def test_one_hemmed_house_does_not_read_as_a_number_of_houses():
    seen = set()
    for name in FILES:
        doshas, md = _shown(name)
        flags = doshas["papa_kartari"]["details"].get("per_house_flags") or {}
        hemmed = [int(k) for k, v in flags.items() if v]
        seen.add(min(len(hemmed), 2))
        if len(hemmed) == 1:
            assert f"House hemmed in by malefics (only the Lagna and the Moon count for the dosha): the {TH[hemmed[0]]}" in _part(md, "papa_kartari")
    assert seen >= {1, 2}


def test_the_factors_of_a_pitru_combination_are_said_once():
    doshas, md = _shown("asterwise_get_doshas.guru_chandal_and_pitru")
    details, part = doshas["pitru_dosha"]["details"], _part(md, "pitru_dosha")
    head = part.split("- General conditions")[0]
    assert details["factors"] and all(head.count(factor) == 1 for factor in details["factors"])
    assert "weight" not in head.lower()  # always 1 in the API; it reads as a grade, and the verses give none


def test_nadi_dosha_is_not_called_absent():
    """It compares two charts: for one chart nobody has checked it."""
    for name in FILES:
        md = _shown(name)[1]
        assert "- **Not checked, because it compares two charts**: Nadi Dosha\n" in md
        absent = [x for x in md.split("\n") if x.startswith("- **Not present**")]
        assert not any("Nadi" in x for x in absent)
        if "### Not present: what was checked" in md:
            assert "Nadi" not in md.split("### Not present: what was checked")[1].split("\n### ")[0]


def _groups(md: str) -> dict[str, str]:
    return dict(re.findall(r"^- \*\*([^*]+)\*\*: (.+)$", md.split("\n###")[0], re.M))


@pytest.mark.parametrize("name", FILES)
def test_without_a_birth_time_nothing_that_rests_on_the_lagna_is_a_fact(name: str):
    doshas, md = _shown(name)
    no_time = "no_birth_time" in name
    assert all((words in md) is no_time for words in ("**No birth time was given**", "(for sunrise only)", "(for the Moon at sunrise)"))
    groups = _groups(md)
    assert ("Not decided without the birth time" in groups) is no_time
    if not no_time:
        return
    undecided = groups["Not decided without the birth time"]
    for key, block in doshas.items():
        for line in _part(md, key).split("\n\n")[0].split("\n"):
            # Every house of the chart comes from the Lagna; a house counted from the Moon or Venus does not.
            own_house = re.search(r"\bLagna\b|9th lord|the \d+(st|nd|rd|th) house|in house \d", line) and not re.match(r"\s*- (From (the Moon|Venus):|Whatever the Lagna is)", line)
            if line.lstrip().startswith("- ") and own_house and len(line) < 400:
                assert line.endswith("(for sunrise only)"), (key, line)
        if block["present"] and block["needs_birth_time"] and _label(key) in undecided:
            assert "What it means, if the real birth time confirms it:" in _part(md, key)


_AT_SUNRISE = "Not present for the Moon at sunrise (the birth time is needed to be sure)"
_PRESENT_AT_SUNRISE = "Present for the Moon at sunrise (the birth time is needed to be sure)"


@pytest.mark.parametrize("key,details,present,group", [
    ("kaal_sarp", {}, True, _PRESENT_AT_SUNRISE),  # by sign; the Lagna only names the type
    ("shani_dosha", {"affliction_conditions": ["Saturn in house 8"]}, True, "Not decided without the birth time"),
    ("shani_dosha", {"affliction_conditions": ["Saturn in house 8", "Saturn combust"]}, True, "Present"),
    ("papa_kartari", {"lagna": True, "chandra": False}, True, "Not decided without the birth time"),
    ("papa_kartari", {"lagna": False, "chandra": True}, True, _PRESENT_AT_SUNRISE),
    ("pitru_dosha", {}, True, "Not decided without the birth time"),
    ("gulika", {}, True, "Not decided without the birth time"),
    ("mangal_dosha", {"from_moon": True, "cancellations": ["Jupiter aspects or conjoins Mars"]}, False, "Formed, but canceled"),
    ("mangal_dosha", {"from_moon": False, "cancellations": ["Mars in own sign or exaltation"]}, False, "Not present"),
    ("new_dosha", {}, True, "Not decided without the birth time"),
    ("mangal_dosha", {"from_moon": True, "cancellations": ["Ascendant-specific cancellation (Yogakaraka Lagna)"]}, False,
     "Not decided without the birth time"),
    ("mangal_dosha", {"from_moon": True, "cancellations": []}, True, "Not decided without the birth time"),
    ("kemadruma_dosha", {"formed": True, "cancellations": ["Planet in a kendra from the Ascendant (Sun)"]}, False,
     "Not decided without the birth time"),
])
def test_what_can_be_said_without_a_birth_time(key: str, details: dict[str, Any], present: bool, group: str):
    block = {"present": present, "types": [], "details": details, "needs_birth_time": True}
    md = doshas_md({"data": {"doshas": {key: block}, "birth_time_provided": False}})
    assert _label(key) in _groups(md)[group]


@pytest.mark.parametrize("key,types,details,present,group,remark", [
    ("grahan_dosha", ["Chandra Grahan (Rahu)"], {}, True, _PRESENT_AT_SUNRISE, ""),
    ("grahan_dosha", ["Surya Grahan (Rahu)"], {}, True, "Present", ""),
    ("grahan_dosha", ["Surya Grahan (Rahu)", "Chandra Grahan (Rahu)"], {}, True, "Present", ""),
    ("grahan_dosha", [], {}, False, _AT_SUNRISE, ""),
    ("gandmool_dosha", [], {}, True, _PRESENT_AT_SUNRISE, ""),
    ("gandmool_dosha", [], {}, False, _AT_SUNRISE, ""),
    ("kaal_sarp", ["Anant"], {}, True, _PRESENT_AT_SUNRISE, " (its type needs the birth time)"),
    ("kaal_sarp", [], {}, False, _AT_SUNRISE, ""),
    ("kaal_amrit", [], {}, True, _PRESENT_AT_SUNRISE, " (the mirror of Kaal Sarp, not a dosha)"),
    ("kaal_amrit", [], {}, False, _AT_SUNRISE, ""),
    ("kemadruma_dosha", [], {"formed": False}, False, _AT_SUNRISE, ""),
    ("papa_kartari", [], {"chandra": True}, True, _PRESENT_AT_SUNRISE, ""),
    ("shrapit_dosha", [], {}, False, "Not present", ""),
    ("shrapit_dosha", [], {}, True, "Present", ""),
    ("guru_chandal", [], {}, False, "Not present", ""),
    ("mangal_dosha", [], {"from_moon": True, "from_venus": False, "cancellations": ["Venus aspects or conjoins Mars"]}, False,
     "Formed, but canceled", " (for the Moon at sunrise)"),
    ("mangal_dosha", [], {"from_moon": True, "from_venus": True, "cancellations": ["Venus aspects or conjoins Mars"]}, False,
     "Formed, but canceled", ""),
    ("new_dosha", [], {}, False, _AT_SUNRISE, ""),
])
def test_the_lists_at_the_top_say_what_rests_on_the_moon(key, types, details, present, group, remark):
    """The Moon moves on during the day: "not present" can be as wrong as "present" at the real birth time."""
    needs = key in ("kaal_sarp", "papa_kartari", "mangal_dosha") and (present or key == "mangal_dosha")
    block = {"present": present, "types": types, "details": details, "needs_birth_time": needs}
    groups = _groups(doshas_md({"data": {"doshas": {key: block}, "birth_time_provided": False}}))
    assert groups[group] == _label(key) + remark
    assert groups["Present"] == (_label(key) if group == "Present" else "none for certain")
    with_time = _groups(doshas_md({"data": {"doshas": {key: {**block, "needs_birth_time": False}}, "birth_time_provided": True}}))
    assert _AT_SUNRISE not in with_time and "sunrise" not in str(with_time)


def test_a_cancellation_that_does_not_need_the_birth_time_is_said_as_a_fact():
    part = _part(_shown("asterwise_get_doshas.no_birth_time")[1], "mangal_dosha")
    assert "- Whatever the Lagna is, Mangal Dosha is not present: Jupiter aspects or conjoins Mars\n" in part
    for name in ("asterwise_get_doshas", "asterwise_get_doshas.kaal_sarp_no_birth_time"):  # nothing open; nothing certain
        assert "Whatever the Lagna is" not in _shown(name)[1]


def test_a_canceled_dosha_does_not_read_as_severe():
    doshas, md = _shown("asterwise_get_doshas")
    severity = doshas["mangal_dosha"]["details"]["severity"]
    assert not doshas["mangal_dosha"]["present"] and severity
    part = _part(md, "mangal_dosha")
    assert f"- Severity before the cancellation: {severity}" in part and "- Severity: " not in part
    assert "severity:" not in _groups(md)["Formed, but canceled"]


def test_the_reasons_are_words_and_not_rule_numbers():
    for name in FILES:
        md = _shown(name)[1]
        assert "#79" not in md and "cond " not in md and "Yogakaraka Lagna" not in md


def test_sade_sati_is_not_denied_from_a_birth_chart():
    for name in FILES:
        md = _shown(name)[1]
        assert "Sade Sati: not checked here" in md and "Sade Sati from natal" not in md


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
    top = shown.split("## All details")[0]
    assert "- **Rajju**: " in top and "- **Vedha**: " in top
    answer = _answer("asterwise_get_compatibility")["data"]["classical_vetoes"]
    assert all(shown.count(answer[code]["description"]) == 1 for code in ("rajju", "vedha"))
    assert "**A Veto Still Counts**: " in shown and "has_veto" not in shown.lower().replace(" ", "_")


@pytest.mark.parametrize("tool", ["asterwise_get_porutham", "asterwise_get_thirumana_porutham"])
def test_a_check_that_passed_does_not_read_as_a_veto(tool: str, monkeypatch):
    shown = _call(monkeypatch, tool, _answer(tool), {"person1": BIRTH, "person2": BIRTH})
    assert "Is Veto" not in shown and shown.replace("**", "").count("Can Rule Out A Match When It Fails: Yes") == 2


def test_dashakoot_names_the_two_nakshatras(monkeypatch):
    answer = _answer("asterwise_get_dashakoot")
    answer["data"]["supplementary"]["vedha"] |= {"boy_nakshatra": 0, "girl_nakshatra": 26}
    shown = _call(monkeypatch, "asterwise_get_dashakoot", answer, {"person1": BIRTH, "person2": BIRTH})
    assert "Boy Nakshatra: Ashwini" in shown and "Girl Nakshatra: Revati" in shown
    code = _call(monkeypatch, "asterwise_get_dashakoot", answer, {"person1": BIRTH, "person2": BIRTH, "response_format": "json"})
    assert json.loads(code)["data"]["supplementary"]["vedha"]["girl_nakshatra"] == 26


def test_the_lo_shu_grid_says_which_number_is_counted(monkeypatch):
    answer = _answer("asterwise_get_lo_shu_grid")
    answer["data"]["grid"] = [[1, 0, 2], [0, 5, 0], [0, 3, 0]]
    shown = _call(monkeypatch, "asterwise_get_lo_shu_grid", answer, {"date": "1990-01-01"})
    assert "Top Row: 4: 1, 9: 0, 2: 2" in shown
    assert "Middle Row: 3: 0, 5: 5, 7: 0" in shown
    assert "Bottom Row: 8: 0, 1: 3, 6: 0" in shown


def test_the_tamil_panchanga_names_yamagandam_once_with_its_tamil_name(monkeypatch):
    shown = _call(monkeypatch, "asterwise_get_tamil_panchanga", _answer("asterwise_get_tamil_panchanga"),
                  {"date": "2026-12-25", "lat": 13.08, "lon": 80.27, "timezone": "Asia/Kolkata"})
    assert shown.count("Yamagandam (in Tamil: Emagandam)") == 1 and shown.count("Emagandam") == 1


@pytest.mark.parametrize("key,block,said", [
    ("gandmool_dosha", {"details": {}}, True),
    ("grahan_dosha", {"types": ["Chandra Grahan Dosha (Rahu)"], "details": {}}, True),
    ("grahan_dosha", {"types": ["Surya Grahan Dosha (Rahu)"], "details": {}}, False),
    ("papa_kartari", {"details": {"chandra": True}, "needs_birth_time": True}, True),
    ("shrapit_dosha", {"details": {}}, False),
])
def test_a_dosha_from_the_moon_says_so_without_a_birth_time(key: str, block: dict[str, Any], said: bool):
    for given in (False, True):
        block = {**block, "present": True, "needs_birth_time": block.get("needs_birth_time", False) and not given}
        md = doshas_md({"data": {"doshas": {key: block}, "birth_time_provided": given}})
        assert (_PRESENT_AT_SUNRISE in _groups(md)) is (said and not given)
        assert (_label(key) in _groups(md)["Present"]) is not (said and not given)


def test_gandmool_and_kaal_sarp_rest_on_the_moon():
    for name, key, start in (("gandmool_and_grahan", "gandmool_dosha", "- Pada: "), ("kaal_sarp", "kaal_sarp", "- All seven grahas ")):
        answer = without_old_names("asterwise_get_doshas", _answer(f"asterwise_get_doshas.{name}"))
        for given in (True, False):
            answer["data"]["birth_time_provided"] = given
            line = next(x for x in _part(doshas_md(answer), key).split("\n") if x.startswith(start))
            assert line.endswith("(for the Moon at sunrise)") is (not given)


def _mangal(rows: list[dict[str, Any]], **more: Any) -> str:
    details = {"mars_house": 3, "moon_house": 4, "venus_house": 10, "per_reference": rows, "cancellations": [], "retrograde_potency": False, **more}
    block = {"present": True, "types": [], "details": details, "needs_birth_time": True}
    return doshas_md({"data": {"doshas": {"mangal_dosha": block}, "birth_time_provided": False}})


def test_not_canceled_needs_the_lagna_from_every_point():
    """A Karka or Simha Lagna cancels Mangal Dosha from the Moon and Venus too."""
    row = {"ref": "Moon", "ref_id": "moon", "mars_house": 4, "severity": "lower", "cancelled": False, "cancelled_by": []}
    assert "From the Moon: Mars in the 4th house; severity lower; not canceled (for sunrise only)" in _mangal([row])
    row |= {"cancelled": True, "cancelled_by": ["Jupiter aspects or conjoins Mars"]}  # this one holds for every Lagna
    assert "From the Moon: Mars in the 4th house; severity lower; canceled by: Jupiter aspects or conjoins Mars (for the Moon at sunrise)\n" in _mangal([row])


def test_each_point_names_its_own_reason():
    rows = [{"ref": "Lagna", "ref_id": "ascendant", "mars_house": 3, "severity": "high", "cancelled": True, "cancelled_by": ["House-specific sign exception (#79 cond 4)"]},
            {"ref": "Moon", "ref_id": "moon", "mars_house": 4, "severity": "lower", "cancelled": False, "cancelled_by": []}]
    # The only cancellation, and the dosha stands: it belongs to the Lagna's line, not to the whole dosha.
    alone = _mangal(rows, cancellations=["House-specific sign exception (#79 cond 4)"])
    assert "severity high; canceled by: Mars is in a sign that is an exception" in alone and "- Canceled by" not in alone
    md = _mangal(rows, cancellations=["House-specific sign exception (#79 cond 4)", "Venus aspects or conjoins Mars"])
    assert "From the Lagna: Mars in the 3rd house; severity high; canceled by: Mars is in a sign that is an exception" in md
    assert "From the Moon: Mars in the 4th house; severity lower; not canceled" in md


def test_a_new_point_beside_lagna_moon_and_venus_is_shown():
    assert "Sun" in _mangal([{"ref": "Sun", "ref_id": "sun", "mars_house": 7, "severity": "high", "cancelled": False, "cancelled_by": []}])


@pytest.mark.parametrize("odd", [[{"a": "Read this."}], 7, "Read this.", {"a": "Read this."}])
@pytest.mark.parametrize("key,field", [("mangal_dosha", "cancellations"), ("shani_dosha", "affliction_conditions"), ("kemadruma_dosha", "cancellations")])
def test_an_odd_shape_never_stops_the_answer_without_a_birth_time(key: str, field: str, odd: Any):
    answer = without_old_names("asterwise_get_doshas", _answer("asterwise_get_doshas.no_birth_time"))
    answer["data"]["doshas"][key]["details"][field] = odd
    assert ("7" if odd == 7 else "Read this.") in _part(doshas_md(answer), key)


def test_an_unknown_field_is_shown_when_it_is_false_or_zero_and_marked_when_it_may_need_the_lagna():
    details = {"brand_new": False, "other_new": 0}
    for needs in (False, True):
        block = {"present": True, "types": [], "details": details, "needs_birth_time": needs}
        md = doshas_md({"data": {"doshas": {"gulika": block}, "birth_time_provided": not needs}})
        end = " (for sunrise only)" if needs else ""
        assert f"- Brand new: no{end}\n" in md + "\n" and f"- Other new: 0{end}\n" in md + "\n"


def test_the_degree_of_gulika_is_the_one_in_its_sign():
    for name in FILES:
        doshas, md = _shown(name)
        d = doshas["gulika"]["details"]
        degree = float(re.search(r"Gulika at ([\d.]+)° ", _part(md, "gulika"))[1])
        assert degree == pytest.approx(d["longitude"] - 30 * d["sign_index"], abs=1e-3) and 0 <= degree < 30


def test_the_vetoes_stay_under_all_details(monkeypatch):
    answer = _answer("asterwise_get_compatibility")
    answer["data"]["classical_vetoes"]["rajju"] |= {"present": True, "counted": True, "rajju_type": "Pada"}
    shown = _call(monkeypatch, "asterwise_get_compatibility", answer, {"person1": BIRTH, "person2": BIRTH}).split("## All details")[1]
    assert "Rajju Type: Pada" in shown and "**Vedha**" in shown and "**Veto Note**: " in shown


def test_an_answer_without_the_vedha_block_is_shown(monkeypatch):
    for more in (None, {}, {"vedha": None}, {"vedha": {"boy_nakshatra": None, "girl_nakshatra": 40}}):
        answer = _answer("asterwise_get_dashakoot")
        answer["data"]["supplementary"] = more
        assert "- **Score**: 8 of 10 (Excellent)\n" in _call(monkeypatch, "asterwise_get_dashakoot", answer, {"person1": BIRTH, "person2": BIRTH})


@pytest.mark.parametrize("name", FILES)
def test_each_line_says_what_it_rests_on_in_one_of_two_ways(name: str):
    """The same answer with and without a birth time: the lines are the same but for the two remarks."""
    answer = without_old_names("asterwise_get_doshas", _answer(name))
    seen = {}
    for given in (True, False):
        answer["data"]["birth_time_provided"] = given
        for block in answer["data"]["doshas"].values():
            block["needs_birth_time"] = False
        seen[given] = [x for x in doshas_md(answer).split("\n") if x.lstrip().startswith("- ") and "**" not in x]
    assert [re.sub(r" \(for (sunrise only|the Moon at sunrise)\)$", "", x) for x in seen[False]] == seen[True]
    marked = [x for x in seen[False] if x.endswith((" (for sunrise only)", " (for the Moon at sunrise)"))]
    assert marked and all(" (for " not in x for x in seen[True])
    advice = {r for block in answer["data"]["doshas"].values() for r in block.get("remedies") or []}
    for line in (x for x in seen[False] if x.lstrip()[2:] not in advice):
        if re.search(r"Lagna|Gulika", line) and not re.search(r"Whatever the Lagna is|weak|not strong", line):
            assert line.endswith(" (for sunrise only)"), line
        elif re.search(r"\bMoon\b", line):
            assert line in marked, line


_ON_A_LINE = {
    r"Saturn afflicted at birth: no": LAGNA, r"What afflicts Saturn: Saturn in house": LAGNA, r"Saturn by sign": "", r"Sade Sati": "",
    r"Houses? hemmed in by malefics": LAGNA, r"Lagna hemmed in": LAGNA, r"Moon hemmed in": MOON, r"Malefics in this chart": MOON,
    r"Severity": LAGNA, r"No classical father": LAGNA, r"General conditions of the Sun": LAGNA, r"Gulika (in|at) ": LAGNA, r"Worked out from part": LAGNA,
    r"Chandra Grahan Dosha": MOON, r"Surya Grahan Dosha": "", r"All seven grahas": MOON, r"Type: \w+, named after": LAGNA, r"Rahu in \w+, Ketu in": "",
    r"Not formed": MOON, r"Kemadruma formed": LAGNA, r"Pada: ": MOON, r"In the pada at the junction": MOON, r"Jupiter in the same sign": "",
    r"From the Lagna": LAGNA, r"From the Moon": "either", r"Whatever the Lagna is": "", r"Mars retrograde": "",
}


def test_every_kind_of_line_has_its_own_remark_without_a_birth_time():
    met = set()
    for name in (n for n in FILES if "no_birth_time" in n):
        for line in _shown(name)[1].split("\n### ", 1)[1].split("\n"):
            for start, mark in _ON_A_LINE.items():
                if re.match(rf"\s*- {start}", line):
                    met.add(start)
                    said = next((m for m in (LAGNA, MOON) if line.endswith(m)), "")
                    assert said == mark or (mark == "either" and said), line
    assert set(_ON_A_LINE) - met == set()


def test_the_parts_stand_in_the_order_of_the_lists_at_the_top():
    states = ["present", "formed, but canceled", "not decided without the birth time"]
    met = set()
    for name in FILES:
        titles = [next(s for s in states if s in x) for x in re.findall(r"^### [^:\n]+: (.+)$", _shown(name)[1], re.M) if x != "what was checked"]
        assert titles == sorted(titles, key=states.index)
        met |= set(titles)
    assert met == set(states)


@pytest.mark.parametrize("key", ["mangal_dosha", "shani_dosha", "kaal_sarp", "kaal_amrit", "grahan_dosha", "guru_chandal", "shrapit_dosha",
                                 "kemadruma_dosha", "papa_kartari", "pitru_dosha", "gandmool_dosha", "gulika"])
def test_a_type_that_is_new_for_a_dosha_is_shown_and_an_odd_one_does_not_stop_the_answer(key: str):
    for name in FILES:
        block = _answer(name)["data"]["doshas"][key]
        assert "A new kind" in doshas_md({"data": {"doshas": {key: {**block, "types": ["A new kind"]}}, "birth_time_provided": True}})
        for odd in (True, 7, "A new kind", {"name": "A new kind"}):
            for no_time in (True, False):
                assert key.split("_")[0] in doshas_md({"data": {"doshas": {key: {**block, "types": odd}}, "birth_time_provided": not no_time}}).lower()


def test_a_verse_the_name_does_not_hold_is_not_dropped():
    block = _answer("asterwise_get_doshas.guru_chandal_and_pitru")["data"]["doshas"]["pitru_dosha"]
    assert block["details"]["combinations_detail"][0]["verse"] in block["details"]["combinations_detail"][0]["combination"]
    block["details"]["combinations_detail"][0]["verse"] = "99.1"
    assert "99.1" in doshas_md({"data": {"doshas": {"pitru_dosha": block}, "birth_time_provided": True}})


def test_a_severity_is_not_said_to_come_from_a_canceled_point():
    row = {"ref": "Lagna", "ref_id": "lagna", "mars_house": 2, "severity": "lower", "cancelled": True, "cancelled_by": ["House-specific sign exception (#79 cond 4)"]}
    moon = {**row, "ref": "Moon", "ref_id": "moon", "mars_house": 7, "severity": "high", "cancelled": False, "cancelled_by": []}
    details = {"mars_house": 2, "moon_house": 7, "venus_house": 5, "severity": "lower", "per_reference": [row, moon], "cancellations": [], "retrograde_potency": False}

    def line(present: bool) -> str:
        md = doshas_md({"data": {"doshas": {"mangal_dosha": {"present": present, "types": [], "details": details}}, "birth_time_provided": True}})
        assert "From the Moon: Mars in the 7th house" in md  # told in sentences, not as a plain list
        return re.search(r"^- (Severity: .+)$", md, re.M)[1]

    assert line(True) == "Severity: lower"
    details["per_reference"] = [{**row, "cancelled": False, "cancelled_by": []}, moon]
    assert line(True) == "Severity: lower (taken from the Lagna)"


@pytest.mark.parametrize("times", [1, 5])
@pytest.mark.parametrize("name", ["Rajju", "Vedha"])
def test_a_text_at_the_top_is_not_said_or_pointed_to_again(name, times, monkeypatch):
    """The API repeats a counted Rajju or Vedha under the concerns; from 240 characters on the repeat is a pointer."""
    answer = _answer("asterwise_get_compatibility")
    text = (f"{name} Dosha (Kati): both Moon nakshatras are in one group. " * times).strip()
    answer["data"]["classical_vetoes"][name.lower()] |= {"present": True, "counted": True, "description": text}
    veto = {"veto_type": name, "veto_type_id": name.lower(), "severity": "critical", "description": text, "body_part": "Kati", "body_part_id": "kati", "nakshatra_pair": None}
    answer["data"]["compatibility_narrative"]["concerns"].append(veto)
    shown = _call(monkeypatch, "asterwise_get_compatibility", answer, {"person1": BIRTH, "person2": BIRTH})
    assert shown.count(text) == 1 and "identical to" not in shown and "same as" not in shown
    assert f"- {name}, counted against the match (severity: critical): see {name} at the top\n" in shown
    veto["description"] = "Another text."
    shown = _call(monkeypatch, "asterwise_get_compatibility", answer, {"person1": BIRTH, "person2": BIRTH})
    assert f"- {name}, counted against the match (severity: critical; body part: Kati): Another text.\n" in shown


def test_the_lagna_in_a_reason_or_a_note_is_marked():
    """A Lagna that cancels or eases Mangal Dosha at sunrise is not a fact without the birth time."""
    lord = "Ascendant-specific reduction (Mars as Lagna lord): severity lowered one tier (#79 cond 5)"
    yogakaraka = "Ascendant-specific cancellation (Yogakaraka Lagna)"
    row = {"ref": "Moon", "ref_id": "moon", "mars_house": 4, "severity": "lower", "cancelled": True, "cancelled_by": [yogakaraka]}
    md = _mangal([row], notes=[lord], cancellations=[yogakaraka, "Jupiter aspects or conjoins Mars"])
    assert "(a very helpful planet) (for sunrise only)\n" in md.split("- From the Moon: ")[1]
    assert "- Mars rules the Lagna, so the severity is one step lower (for sunrise only)\n" in md


def test_the_severity_is_taken_from_the_lagna_only_when_it_is():
    for name in FILES:
        doshas, md = _shown(name)
        details = doshas["mangal_dosha"]["details"]
        points, lagna = details["reference_points"], next((r for r in details["per_reference"] if r["ref"] == "Lagna"), None)
        named = bool(lagna) and len(points) > 1 and not (doshas["mangal_dosha"]["present"] and lagna["cancelled"])
        assert ("(taken from the Lagna)" in md) is named


def test_the_text_of_a_dosha_from_the_moon_is_conditional():
    part = _part(_shown("asterwise_get_doshas.grahan_and_gandmool_no_birth_time")[1], "gandmool_dosha")
    assert "What it means, if the real birth time confirms it:" in part


@pytest.mark.parametrize("details", [{"pada": "third"}, {"lord": "Ketu"}])
def test_a_new_value_of_a_dosha_from_the_moon_is_marked(details):
    answer = without_old_names("asterwise_get_doshas", _answer("asterwise_get_doshas.grahan_and_gandmool_no_birth_time"))
    answer["data"]["doshas"]["gandmool_dosha"]["details"] |= details
    lines = _part(doshas_md(answer), "gandmool_dosha").split("\n\n")[0].split("\n")[1:]
    assert lines and all(line.endswith(MOON) for line in lines)
    new = {"present": True, "types": [], "details": {}, "needs_birth_time": False}
    assert f"**Present**: none for certain\n- **{_PRESENT_AT_SUNRISE}**: New Dosha\n" in doshas_md({"data": {"doshas": {"new_dosha": new}, "birth_time_provided": False}})


def test_every_nakshatra_number_has_its_name():
    from tools.matchmaking import _NAKSHATRAS
    assert " ".join(_NAKSHATRAS) == (
        "Ashwini Bharani Krittika Rohini Mrigashira Ardra Punarvasu Pushya Ashlesha Magha Purva Phalguni Uttara Phalguni Hasta "
        "Chitra Swati Vishakha Anuradha Jyeshtha Mula Purva Ashadha Uttara Ashadha Shravana Dhanishta Shatabhisha "
        "Purva Bhadrapada Uttara Bhadrapada Revati")


@pytest.mark.parametrize("tool,arguments", [
    ("asterwise_get_compatibility", {"person1": BIRTH, "person2": BIRTH}), ("asterwise_get_porutham", {"person1": BIRTH, "person2": BIRTH}),
    ("asterwise_get_thirumana_porutham", {"person1": BIRTH, "person2": BIRTH}), ("asterwise_get_dashakoot", {"person1": BIRTH, "person2": BIRTH}),
    ("asterwise_get_lo_shu_grid", {"date": "1990-01-01"}),
])
def test_codes_nulls_and_ids_are_not_in_the_readable_answer(tool, arguments, monkeypatch):
    answer = _answer(tool)
    answer["data"]["a_null"] = None
    shown = _call(monkeypatch, tool, answer, arguments)
    assert "null" not in shown.lower() and " Id**" not in shown and "sign_lord" not in shown
