"""Dasha and tarot markdown: readable layout, nothing dropped (2026-12-20)."""
from tools.dasha import _dasha_tree_md, _one_cycle
from tools.tarot import _spread_md


def _md(planet, start, end, **extra):
    return {"planet": planet, "start_date": start, "end_date": end, **extra}


def _dasha(periods):
    return {"success": True, "data": {"periods": periods, "interpretation": {"current_mahadasha": {"planet": "Mercury"}}}}


def test_one_cycle_keeps_the_120_years_after_birth():
    periods = [
        _md("Rahu", "12/11/1985", "26/04/1988", balance_years=2.4541231712329363),
        _md("Rahu", "27/04/2090", "28/04/2108"),  # starts inside the 120 years
        _md("Jupiter", "28/04/2108", "28/04/2124"),  # second cycle: dropped
    ]
    kept = _one_cycle(_dasha(periods), "1985-11-12")["data"]["periods"]
    assert [p["start_date"] for p in kept] == ["12/11/1985", "27/04/2090"]
    # Leap-day births and unreadable dates do not break it.
    assert _one_cycle(_dasha(periods), "1988-02-29")["data"]["periods"]
    assert _one_cycle(_dasha(periods), "not a date")["data"]["periods"] == periods


def test_dasha_markdown_rounds_the_balance_and_has_no_empty_heading():
    md = _dasha_tree_md(_dasha([_md("Rahu", "12/11/1985", "26/04/1988", balance_years=2.4541231712329363)])["data"])
    assert "balance at birth: 2.45 years" in md
    assert "### Current periods" not in md and "## Current periods" in md
    assert "Mercury" in md


def test_spread_markdown_shows_each_card_once_and_keeps_every_field():
    card = {"name": "Six of Swords", "arcana_type": "minor", "suit": "swords", "number": 6, "element": "air",
            "astrology_correspondence": "Mercury in Aquarius", "yes_no": "yes", "description": "A ferryman.",
            "upright_meaning": "Moving on.", "reversed_meaning": "Stuck.", "keywords_upright": ["progress"],
            "keywords_reversed": ["resistance"], "new_field": "kept"}
    spread = {"data": {"spread_type": "three_card", "question": "Job?", "positions": [
        {"card": card, "is_reversed": True, "position": "past", "position_meaning": "The past",
         "active_meaning": "Stuck.", "active_keywords": ["resistance"]}]}}
    md = _spread_md("Three-card spread")(spread)
    assert "### Past: Six of Swords (reversed)" in md
    assert "- Reading: Stuck." in md and "- If upright: Moving on. (keywords: progress)" in md
    assert "Mercury in Aquarius" in md and "A ferryman." in md and "new field: kept" in md
    yes_no = {"data": {"card": card, "is_reversed": False, "answer": "yes", "confidence": "strong",
                       "question": "Rain?", "active_meaning": "Moving on."}}
    md = _spread_md("Yes/No reading")(yes_no)
    assert md.count("Rain?") == 1 and md.count("strong") == 1 and "**Answer: Yes (strong)**" in md
