"""The birth chart says once, in plain words, where the two house counts differ."""
from __future__ import annotations

from tools.natal import _natal_table_md

NOTE = "This planet occupies house 6 by Rashi. Use rasi_house for sign-lord relationships. " * 4


def _chart(moon_chalit: int, *, rasi: int = 6) -> dict:
    return {"data": {"planets": [
        {"planet": "Sun", "sign": "Leo", "house": 1, "rasi_house": 1, "bhava_chalit_house": 1},
        {"planet": "Moon", "sign": "Leo", "house": 6, "rasi_house": rasi, "bhava_chalit_house": moon_chalit,
         "house_system_note": NOTE},
    ], "ascendant": 331.4}}


def test_the_two_house_counts_are_explained_once():
    shown = _natal_table_md(_chart(7))
    assert shown.count("House counts by sign") == 1 and "They differ for Moon (6 and 7)." in shown
    assert "rasi_house" not in shown and "bhava_chalit_house" not in shown and "House System Note" not in shown
    assert "Bhava Chalit House" in shown and "Rasi House" not in shown  # one number, one column


def test_no_note_when_both_counts_agree():
    shown = _natal_table_md(_chart(6))
    assert "House counts by sign" not in shown and "Bhava Chalit House" in shown


def test_a_different_house_by_sign_keeps_its_own_column():
    assert "Rasi House" in _natal_table_md(_chart(7, rasi=5))


def test_a_chart_without_the_second_count_is_untouched():
    assert "Ascendant" in _natal_table_md({"data": {"planets": [{"planet": "Sun", "sign": "Leo", "house": 1}], "ascendant": 1.0}})
