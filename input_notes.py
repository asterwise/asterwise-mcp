"""Facts about a tool's input that its parameter notes cannot carry.

The tool list has a size budget (tests/test_tool_descriptions_compact.py):
Claude's directory refuses a listing whose text and tool list pass 250 KB
together. So an input is explained once, in the note beside the parameter
(models.py, param_docs.py), and not again in the tool's own text. The
INPUT CONTRACT section stays in the tool files for the docs pages
(scripts/export_tool_docs.py) and is no longer sent to clients.

What belongs here: a rule about several parameters together, a limit on a
range, or what a missing birth time does to this tool's answer. Anything
about one parameter belongs in that parameter's note.
"""

from __future__ import annotations

_SPANS = (
    "Levels 3 to 5 without both dates cover a set span from today, or from the one date given: "
    "20 years, 5 years and 6 months. data.date_range says which dates were used; both dates "
    "together choose other years. "
)

# The API's own rule for every matching tool: the two places are not alike, and
# swapping two people changes the result for most couples.
_GROOM_FIRST = "The rule is not symmetric: the groom is person1 and the bride is person2."

INPUT_NOTES: dict[str, str] = {
    "asterwise_get_compatibility": f"{_GROOM_FIRST} For a person given by nakshatra, Mangal dosha is not checked.",
    "asterwise_get_dashakoot": _GROOM_FIRST,
    "asterwise_get_porutham": _GROOM_FIRST,
    "asterwise_get_thirumana_porutham": _GROOM_FIRST,
    "asterwise_get_natal_chart": "Without a birth time, the ascendant, houses and arudhas are approximate.",
    "asterwise_get_divisional_chart": "Without a birth time, the lagna, the houses and the houses table are left out.",
    "asterwise_check_sade_sati": "The date is always today.",
    "asterwise_get_lal_kitab_chart": (
        "The tropical zodiac is not accepted. Without a birth time, houses are approximate."
    ),
    "asterwise_get_lal_kitab_remedies": (
        "The tropical zodiac is not accepted. Without a birth time, houses, and so the remedies, are approximate."
    ),
    "asterwise_get_lal_kitab_annual_chart": "The tropical zodiac is not accepted.",
    "asterwise_get_kp_chart": "ayanamsa is ignored: KP is always used.",
    "asterwise_get_kp_ruling_planets": (
        "Dates run from 1800-01-01 to 2099-12-31. When a daylight-saving change skips or repeats the clock "
        "time, data.local_time_status says so."
    ),
    "asterwise_get_dasha": _SPANS + "In json, dates in periods[] are DD/MM/YYYY.",
    "asterwise_get_char_dasha": "Dates in periods[] are YYYY-MM-DD.",
    "asterwise_get_yogini_dasha": "In json, periods are in data.periods.root[] and their dates are DD/MM/YYYY.",
    "asterwise_get_ashtottari_dasha": (
        _SPANS + "In json, periods are in data.periods.root[] and their dates are DD/MM/YYYY."
    ),
    "asterwise_get_papasamyam": _GROOM_FIRST,
    "asterwise_get_panchanga": "Dates run from 1800 to 2099.",
    "asterwise_get_yogas": "Without a birth time, house-based yogas are approximate.",
    "asterwise_get_doshas": (
        "Without a birth time, doshas that need the ascendant are marked needs_birth_time."
    ),
    "asterwise_check_mobile_number": (
        "Only the digits count, and the country calling code is left out. A '+' or '00' number drops its "
        "country code when it is a valid phone number. With neither a prefix nor a country, only India's "
        "12-digit 91... form is shortened; other numbers are summed as written."
    ),
    "asterwise_get_soul_urge_number": "Y always counts as a consonant.",
    "asterwise_get_personality_number": "Y always counts as a consonant.",
    "asterwise_get_crystal_recommendations": "At least one of zodiac_sign, chakra and intention is needed.",
    "asterwise_get_crystal_recommendations_natal": (
        "The birth time decides the ascendant, and with it every recommendation."
    ),
    "asterwise_get_transits": (
        "The range can span 3 years (1,095 days). Retrograde and direct dates are the same in every zodiac; "
        "only the signs differ."
    ),
    "asterwise_get_western_natal": (
        "timezone defaults to UTC; a wrong timezone moves the Ascendant and the houses."
    ),
    "asterwise_get_western_synastry": "house_system is not used.",
    "asterwise_get_western_composite": "house_system is not used.",
    "asterwise_get_western_solar_return": "house_system is not used.",
    "asterwise_get_western_void_of_course_moon": "The range can span 92 days. Dates are UTC.",
    "asterwise_get_western_eclipses": "The range can span 10 years. Dates are UTC.",
}
