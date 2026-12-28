"""The readable answer: everything once, in words, and nothing lost on the way."""
from __future__ import annotations

import json

import pytest
from fastmcp import Client

from readable import cut, readable
from runtime import structured_markdown
from server import mcp

SUN = {"planet": "Sun", "planet_id": "sun", "sign": "Karka", "sign_id": "cancer", "sign_num": 3, "degree": 117.22697, "is_combust": False}
MOON = {"planet": "Moon", "planet_id": "moon", "sign": "Tula", "sign_id": "libra", "sign_num": 6, "degree": 209.99871, "is_combust": False}


def test_the_api_envelope_is_not_part_of_the_answer():
    md = structured_markdown("T", {"success": True, "message": "success", "data": {"a": 1}})
    assert md == "## T\n\n- **A**: 1"


def test_a_real_message_beside_the_data_stays():
    assert "Rounded to the day" in readable({"success": True, "message": "Rounded to the day", "data": {"a": 1}})


def test_no_nulls_and_no_id_beside_its_name():
    md = readable({"data": {"paksha": "Shukla", "paksha_id": "shukla", "nature": None}})
    assert md == "- **Paksha**: Shukla"


def test_an_id_with_no_name_beside_it_stays():
    assert "sku_1" in readable({"plan_id": "sku_1"})


def test_a_vedic_sign_carries_its_english_name():
    assert readable({"moon_sign": "Tula", "moon_sign_id": "libra"}) == "- **Moon Sign**: Tula (Libra)"


def test_similar_items_are_one_table():
    md = readable({"planets": [SUN, MOON]})
    assert "| Planet | Sign | Degree | Is Combust |" in md
    assert "| Sun | Karka (Cancer) | 117.22 | No |" in md
    assert "Item 1" not in md


def test_a_position_is_cut_and_never_rounded_into_the_next_sign():
    assert "| Moon | Tula (Libra) | 209.99 | No |" in readable({"planets": [SUN, MOON]})
    assert cut(29.9999) == "29.99"
    assert cut(-0.0701) == "-0.07"


def test_a_long_note_follows_the_table_under_its_row():
    note = "This planet sits in two houses. " * 8
    md = readable({"planets": [SUN, {**MOON, "note": note}, {**SUN, "planet": "Mars", "planet_id": "mars"}]})
    table, _, rest = md.partition("- **Moon**")
    assert "| Sun |" in table and note.strip() not in table
    assert note.strip() in rest


def test_what_is_the_same_in_every_row_is_said_once():
    rows = [{"name": n, "retrograde": False, "house": h} for n, h in (("Sun", 1), ("Moon", 2), ("Mars", 3))]
    md = readable({"rows": rows})
    assert "The same for every row: Retrograde: No" in md
    assert "| Name | House |" in md


def test_one_moment_is_shown_on_one_clock():
    md = readable({"rahu_kaal": {"start": "17:27", "start_at": "1994-08-14T17:26:42+05:30", "start_utc": "1994-08-14T11:56:42Z"}})
    assert "Times are local, UTC+05:30" in md
    assert md.endswith("- **Rahu Kaal**: Start: 1994-08-14 17:27")


def test_the_minute_is_the_one_the_api_rounded_to():
    assert "Start: 1994-08-14 09:14" in readable({"slot": {"start": "09:14", "start_at": "1994-08-14T09:14:30+05:30"}})


def test_char_dasha_signs_carry_their_english_name_too():
    assert readable({"rashi": "Karka", "rashi_id": "cancer"}) == "- **Rashi**: Karka (Cancer)"


def test_a_utc_moment_alone_says_utc():
    assert readable({"exact_at": "2026-12-29T17:42:24Z"}) == "- **Exact At**: 2026-12-29 17:42 UTC"


def test_two_zones_are_each_named():
    md = readable({"a": "2026-10-24T12:00:00+02:00", "b": "2026-10-26T12:00:00+01:00"})
    assert "12:00 (UTC+02:00)" in md and "12:00 (UTC+01:00)" in md


def test_a_day_first_date_reads_the_same_as_every_other_date():
    assert readable({"start_date": "14/08/1994"}) == "- **Start Date**: 1994-08-14"


def test_a_place_keeps_enough_digits_to_be_used_again():
    md = readable({"places": [{"name": "Jaipur", "latitude": 26.91240, "longitude": 75.78731}, {"name": "Pune", "latitude": 18.51957, "longitude": 73.85535}]})
    assert "| Jaipur | 26.9124 | 75.7873 |" in md


def test_code_words_become_words_but_slugs_stay():
    md = readable({"dignity": "own_sign", "slug": "tigers_eye"})
    assert "own sign" in md and "tigers_eye" in md


def test_weekdays_and_sign_lists_carry_their_english_names():
    md = readable({"weekdays": ["Somvar"], "weekday_ids": ["monday"], "preferred_lagnas": ["Tula", "Meena"], "preferred_lagna_ids": ["libra", "pisces"]})
    assert "Somvar (Monday)" in md and "Tula (Libra), Meena (Pisces)" in md


def test_sentences_get_a_line_each():
    md = readable({"helped_by": ["The house is good.", "Jupiter looks at it."]})
    assert "- The house is good.\n" in md and "., " not in md


def test_a_small_object_in_every_row_is_a_second_table():
    rows = [{**SUN, "strength": {"domicile": 5, "fall": 0}}, {**MOON, "strength": {"domicile": 0, "fall": -4}}]
    md = readable({"planets": rows})
    assert "**Strength**" in md and "| Planet | Domicile | Fall |" in md and "| Moon | 0 | -4 |" in md


def test_an_empty_list_is_an_answer():
    assert readable({"missing_numbers": []}) == "- **Missing Numbers**: none"


@pytest.mark.parametrize(
    ("tool", "arguments", "says"),
    [
        ("asterwise_get_natal_chart", {"birth": {"date": "14/08/1994", "lat": 26.9, "lon": 75.8}}, "birth.date: '14/08/1994' is not a date as YYYY-MM-DD"),
        ("asterwise_get_natal_chart", {"birth": {"date": "1994-08-14", "time": "6:20 am", "lat": 26.9, "lon": 75.8}}, "birth.time: '6:20 am' is not a 24-hour time as HH:MM"),
        ("asterwise_get_natal_chart", {"birth": {"date": "1994-08-14", "lat": 260, "lon": 75.8}}, "birth.lat: '260' is out of range; it must be at most 90"),
        ("asterwise_get_natal_chart", {"birth": {"date": "1994-13-45", "lat": 26.9, "lon": 75.8}}, "does not exist in the calendar"),
        ("asterwise_get_crystal", {"crystal_name": "amethyst"}, "crystal_name is not an input of this tool. Its inputs are: name"),
        ("asterwise_get_crystal", {}, "name is missing"),
    ],
)
async def test_a_wrong_input_is_explained_in_plain_words(tool, arguments, says):
    async with Client(mcp) as client:
        result = await client.call_tool(tool, arguments, raise_on_error=False)
    text = "\n".join(getattr(part, "text", "") for part in result.content)
    assert result.is_error
    assert says in text, text
    for raw in ("pydantic", "validation error", "input_value", "type="):
        assert raw not in text


async def test_every_matching_tool_says_who_comes_first():
    async with Client(mcp) as client:
        tools = {t.name: t.description or "" for t in await client.list_tools()}
    matching = [n for n in tools if n.endswith(("get_compatibility", "dashakoot", "porutham", "papasamyam")) and "western" not in n]
    assert len(matching) == 5
    for name in matching:
        assert "the groom is person1 and the bride is person2" in tools[name], name


def test_json_is_untouched_by_the_readable_layout():
    from models import ResponseFormat
    from runtime import format_tool_result

    data = {"success": True, "data": {"planets": [SUN, MOON], "nature": None}}
    assert json.loads(format_tool_result(data, ResponseFormat.JSON, lambda d: "")) == data


def test_a_universal_time_needs_no_note_about_the_zone():
    shown = readable({"data": {"generated_at": "2026-12-28T18:35:10.595079+00:00", "sign": "leo"}})
    assert "18:35 UTC" in shown and "Times are local" not in shown
    # A local time next to it still gets one.
    shown = readable({"data": {"generated_at": "2026-12-28T18:35:10+00:00", "sunrise": "2026-12-29T07:10:00+05:30"}})
    assert "Times are local, UTC+05:30, unless marked UTC." in shown
