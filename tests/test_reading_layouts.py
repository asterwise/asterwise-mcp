"""The readings of a birth chart, its transits and its dashas: the answer first, the numbers after it, nothing lost."""

from __future__ import annotations

import copy
import re

import pytest

from reading_layout import gochar_md, natal_reading_md
from tools.dasha import _dasha_tree_md
from tools.natal import _natal_table_md

SUN = {
    "planet": "Sun", "planet_id": "sun", "transit_sign": "Dhanu", "transit_sign_id": "sagittarius", "transit_degree": 16.35, "house_from_moon": 1,
    "is_favorable_from_moon": False, "favorable_reason": "The place decides.", "sign_until": "2027-01-14", "sign_returns_on": None,
    "transit_outlook": "effort", "interpretation": "Energy goes quickly.", "helped_by": [], "held_back_by": ["A hard place.", "Saturn looks on."],
    "themes": ["self", "new beginnings"], "quality": "unfavorable", "house_rule_quality": "unfavorable",
    "house_rule_interpretation": "Tiring work.", "house_rule_themes": ["self", "new beginnings"], "vedha_blocking_planet": None,
}
MARS = {**SUN, "planet": "Mars", "planet_id": "mars", "transit_degree": 2.5, "transit_outlook": "good", "sign_returns_on": "2027-04-26", "helped_by": ["A good place."],
        "held_back_by": [], "quality": "favorable", "is_favorable_from_moon": True, "house_rule_themes": ["other themes"]}
GOCHAR = {"success": True, "message": "success", "data": {
    "natal": {"moon_sign": "Dhanu", "moon_sign_id": "sagittarius"}, "target_date": "2027-01-01", "transits": [SUN, MARS, {**SUN, "planet": "Venus"}],
    "summary": {"overview": "Support comes from Mars.", "favorable_count": 1, "sade_sati_active": False}, "birth_time_provided": True}}


def test_transits_start_with_the_day_and_give_each_planet_its_reasons():
    md = gochar_md(GOCHAR)
    assert md.startswith("## Gochar (transits) on 2027-01-01\n\nSupport comes from Mars.\n\n- **Natal**: Moon Sign: Dhanu (Sagittarius)")
    assert "**Sun: effort**, in this sign until 2027-01-14\nEnergy goes quickly.\n- Held back by: A hard place. Saturn looks on.\n- Themes: self, new beginnings\n" in md
    assert "**Mars: good**, in this sign until 2027-01-14, back in it on 2027-04-26\n" in md and "- Helped by: A good place.\n" in md
    assert md.index("### Planet by planet") < md.index("Positions And Rules") and "The same for every row: Transit Sign: Dhanu (Sagittarius)" in md
    assert "| Sun | 16.35 |" in md and "| Mars | 2.5 |" in md
    assert "Success" not in md and "Birth Time" not in md and "None" not in md
    assert "other themes" in md and md.count("self, new beginnings") == 3  # the second list only where it differs


def test_a_new_or_odd_field_of_a_transit_is_still_shown():
    answer = copy.deepcopy(GOCHAR)
    answer["data"]["transits"][0] |= {"brand_new": "Read this.", "themes": {"a": "And this."}}
    answer["data"]["summary"]["sade_sati_interpretation"] = {"modern": "And that too."}
    answer["data"]["birth_time_provided"] = False
    md = gochar_md(answer)
    for text in ("Read this.", "And this.", "And that too.", "**Birth Time Provided**: No"):
        assert text in md


def test_what_the_api_says_beside_the_transits_is_shown():
    md = gochar_md({**GOCHAR, "message": "Calculated with a fallback.", "notice": "Read this first."})
    assert "Calculated with a fallback." in md and "Read this first." in md and md.index("Read this first.") < md.index("### Planet by planet")


def test_a_second_verdict_is_told_for_every_planet_or_for_none():
    """A dash beside one planet would read as "not known"."""
    answer = copy.deepcopy(GOCHAR)  # Mars: favorable, and unfavorable by the house alone
    answer["data"]["transits"][2] |= {"quality": "favorable", "house_rule_quality": "favorable"}
    md = gochar_md(answer)
    table = [[cell.strip() for cell in line.split("|")] for line in md.splitlines() if line.strip().startswith("|")]
    column = table[0].index("Verdict By House Alone")
    rows = [row[column] for row in table if row[1] in ("Sun", "Mars", "Venus")]
    assert rows == ["unfavorable", "unfavorable", "favorable"]
    answer["data"]["transits"][1]["house_rule_quality"] = "favorable"
    assert "Verdict By House Alone" not in gochar_md(answer)


@pytest.mark.parametrize("alone", [True, None, ["odd"], {"a": "odd"}, "odd"])
def test_the_verdict_from_the_moon_is_shown_when_it_differs(alone):
    assert "Favorable From Moon" not in gochar_md(GOCHAR)
    answer = copy.deepcopy(GOCHAR)
    answer["data"]["transits"][0]["is_favorable_from_moon"] = alone  # the Sun's quality is unfavorable
    assert ("Favorable From Moon" in gochar_md(answer)) is (alone is not None)


@pytest.mark.parametrize("change", [{"transits": None}, {"transits": [{"name": "Sun"}]}, {"transits": "none today"}, {"summary": None}])
def test_an_answer_of_another_shape_is_shown_whole(change):
    answer = {"success": True, "data": {**GOCHAR["data"], **change, "other": "Kept."}}
    assert gochar_md(answer).startswith("## Gochar (transits)\n\n") and "Kept." in gochar_md(answer)
    assert "## Gochar" in gochar_md({"message": "x"})


ENTRY = {
    "planet": "Moon", "planet_id": "moon", "house": 6, "classical_text": "A delicate place.", "modern_text": "You notice what others need.",
    "nature": "challenging", "placement_outlook": "mixed", "helped_by": ["Jupiter looks on."], "held_back_by": ["The 6th house asks for care."],
    "dignity": "neutral", "dignity_note": "A neutral sign.", "strength_score": 50.0, "strength_note": "Medium strength.", "is_retrograde": False,
    "retrograde_note": None, "keywords": ["daily work"], "strengths": ["care for others"], "challenges": [],
    "bhavesh_phala": [{"lord_house": 1, "placed_in_house": 6, "functional_role": "1st lord (lagna lord): self and energy. It is always important.",
                       "functional_category": "lagna_lord", "nature": "challenging", "placement_outlook": "mixed", "classical": "Little comfort.",
                       "modern": "You can grow through work."}],
}
NATAL = {"success": True, "data": {"planets": [{"planet": "Moon", "sign": "Dhanu", "house": 6}], "ascendant_sign": "Karka", "ascendant_sign_id": "cancer",
         "moon_sign": "Dhanu", "moon_sign_id": "sagittarius", "moon_nakshatra": "Mula", "interpretation": [ENTRY, {**ENTRY, "planet": "Mars"}],
         "moon_sign_interpretation": {"modern": "A generous heart."}}}


def test_a_birth_chart_with_its_reading_starts_with_the_reading():
    md = _natal_table_md(copy.deepcopy(NATAL))
    assert md.startswith("## Natal chart\n\nRising sign: Karka (Cancer); Moon sign: Dhanu (Sagittarius); Moon nakshatra: Mula\n\n### Planet by planet\n")
    assert ("**Moon: mixed**, house 6\nYou notice what others need.\n- Helped by: Jupiter looks on.\n- Held back by: The 6th house asks for care.\n"
            "- As ruler of house 1 (self and energy; lagna lord), mixed: It is always important. You can grow through work.\n"
            "  - Classical view (challenging): Little comfort.\n- Classical view of this house: A delicate place.\n"
            "- Strength: A neutral sign. Medium strength.\n") in md
    order = [md.index(x) for x in ("### Planet by planet", "Facts Behind The Readings", "A generous heart.", "### The chart", "**Planets**")]
    assert order == sorted(order)
    assert all(text in md for text in ("daily work", "care for others", "challenging", "50"))


def test_a_reading_without_a_birth_time_says_so_before_the_rising_sign():
    answer = copy.deepcopy(NATAL)
    answer["data"] |= {"birth_time_provided": False, "interpretation_note": "This chart is drawn for sunrise."}
    md = _natal_table_md(answer)
    assert md.startswith("## Natal chart\n\nThis chart is drawn for sunrise.\n\nRising sign: Karka (Cancer)") and md.count("drawn for sunrise") == 1
    answer["data"] |= {"birth_time_provided": True, "interpretation_note": "Another note."}
    md = _natal_table_md(answer)
    assert "Another note." in md and not md.startswith("## Natal chart\n\nAnother note.")


@pytest.mark.parametrize("ruled", [None, [], [{"lord_house": 1, "brand_new": "Read this."}], [{"text": "Read this."}], "Read this."])
def test_what_a_planet_rules_is_shown_in_any_shape(ruled):
    answer = copy.deepcopy(NATAL)
    answer["data"]["interpretation"][0]["bhavesh_phala"] = ruled
    md = natal_reading_md(answer)
    assert not ruled or "Read this." in md


@pytest.mark.parametrize("reading", [None, [], "later", [{"text": "No planet."}]])
def test_a_birth_chart_without_a_reading_looks_as_before(reading):
    assert natal_reading_md({"data": {**NATAL["data"], "interpretation": reading}}) is None


def _period(planet: str, start: str, end: str, outlook: str | None = None, sub: list | None = None) -> dict:
    return {"planet": planet, "start_date": start, "end_date": end, "outlook": outlook, "sub": sub}


def test_dashas_start_with_today_and_mark_it_in_the_list():
    periods = [
        _period("Rahu", "21/01/2012", "20/01/2030", "good", [_period("Venus", "09/08/2023", "09/08/2026", "slow"), _period("Sun", "09/08/2026", "04/07/2027", "mixed")]),
        _period("Jupiter", "20/01/2030", "20/01/2046", "mixed", [_period("Sun", "09/08/2026", "04/07/2027", "mixed")]),
    ]
    current = {"current_mahadasha": {"planet": "Rahu", "start_date": "21/01/2012", "outlook": "good"},
               "current_antardasha": {"planet": "Sun", "start_date": "09/08/2026", "outlook": "mixed"}}
    md = _dasha_tree_md({"data": {"periods": periods, "interpretation": current, "birth_time_provided": True}})
    assert md.index("## Current periods") < md.index("## All periods")
    assert "- **Rahu** — 2012-01-21 → 2030-01-20, good (running now)\n" in md and "  - Venus: 2023-08-09 → 2026-08-09, slow\n" in md
    assert "  - Sun: 2026-08-09 → 2027-07-04, mixed (running now)\n" in md and md.count("(running now)") == 2
    assert "good, mixed or slow" in md and "birth time" not in md.lower()


def test_dashas_without_a_birth_time_or_an_outlook():
    dated = {"periods": [_period("Rahu", "21/01/2012", "20/01/2030", "good")], "birth_time_provided": False,
             "interpretation": {"current_mahadasha": {"planet": "Rahu", "start_date": "21/01/2012"}}}
    assert "(running now)" not in _dasha_tree_md({"data": dated}) and "running now" in _dasha_tree_md({"data": {**dated, "birth_time_provided": True}})
    md = _dasha_tree_md({"data": {"periods": [_period("Rahu", "21/01/2012", "20/01/2030")], "interpretation": None, "birth_time_provided": False}})
    assert md.startswith("## Vimshottari Dasha\n\n**No birth time was given**, so the Moon at sunrise was used.")
    assert "- **Rahu** — 2012-01-21 → 2030-01-20\n" in md and "outlook" not in md and "None" not in md
    assert not re.search(r"running now|Current periods", md)
