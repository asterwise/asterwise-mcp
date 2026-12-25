"""The tool list as clients receive it: every fact once, nothing empty.

Claude's directory refuses a listing whose text and tool list pass 250 KB
together (2026-12-22: ours was 283 KB). This middleware changes only what
tools/list and the server card show. Calls are untouched:

- outputSchema is left out. Every tool returns one string, so the schema said
  only ``{"result": string}``. Answers still carry structuredContent, so a
  client that remembers the old list keeps working.
- An optional input reads as its own type, not as "that type or null". Leaving
  it out has always been the way to skip it, and a null is still accepted.
- An input that only takes certain words lists them as an ``enum``, so a client
  never has to read them out of a sentence. Calls stay as forgiving as before
  ("leo" and "Leo" both work): only the list shows the enum. An input that takes
  one name out of a long list shows two real ones as ``examples``.
"""

from __future__ import annotations

from typing import Any

from fastmcp.server.middleware import Middleware

_NULL = {"type": "null"}

_SIGNS = (
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
)
_VEDIC_PLANETS = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu")
_WESTERN_PLANETS = (
    "Sun", "Moon", "Mercury", "Venus", "Mars",
    "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto",
)

# Tool -> input -> the words the API takes. tests/test_tool_list.py keeps every
# name here in step with the real tools.
CHOICES: dict[str, dict[str, tuple[str, ...]]] = {
    "asterwise_get_prashna_chart": {
        "question": (
            "self", "wealth", "siblings", "property", "children", "health",
            "marriage", "death", "travel", "career", "gains", "loss",
        )
    },
    "asterwise_get_western_horary": {
        "house_system": ("placidus", "koch", "equal", "whole_sign")
    },
    "asterwise_get_tarot_suit": {"suit": ("wands", "cups", "swords", "pentacles")},
    "asterwise_get_crystal_by_planet": {"planet": _VEDIC_PLANETS},
    "asterwise_get_crystal_recommendations": {
        "chakra": (
            "Root", "Sacral", "Solar Plexus", "Heart", "Throat", "Third Eye", "Crown",
        ),
        "zodiac_sign": _SIGNS,
    },
    "asterwise_get_horoscope": {"moon_sign": _SIGNS},
    "asterwise_get_planet_nature": {"planet": _VEDIC_PLANETS},
    "asterwise_get_puja_suggestions": {"planet": _VEDIC_PLANETS},
    "asterwise_get_rudraksha": {"planet": _VEDIC_PLANETS},
    "asterwise_get_western_horoscope": {"sun_sign": _SIGNS},
    "asterwise_get_western_planetary_return": {"planet": _WESTERN_PLANETS},
    "asterwise_get_western_zodiac_compatibility": {"sign1": _SIGNS, "sign2": _SIGNS},
}

# Inputs that take one name out of a long list: two names that exist.
EXAMPLES: dict[str, dict[str, tuple[str, ...]]] = {
    "asterwise_get_angel_number": {"number": ("111", "1234")},
    "asterwise_get_crystal": {"name": ("amethyst", "blue-sapphire")},
    "asterwise_get_dream_symbol": {"name": ("snake", "teeth falling out")},
    "asterwise_get_nakshatra_details": {"nakshatra_name": ("Rohini", "Uttara Ashadha")},
    "asterwise_get_tarot_card": {"card_id": ("the-fool", "ace-of-wands")},
}


def without_null_unions(schema: Any) -> Any:
    """``anyOf: [X, null], default: null`` becomes ``X``, at every depth."""
    if isinstance(schema, list):
        return [without_null_unions(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    options = schema.get("anyOf")
    if (
        isinstance(options, list)
        and len(options) == 2
        and _NULL in options
        and "default" in schema
        and schema["default"] is None
    ):
        kept = next(option for option in options if option != _NULL)
        own = {k: v for k, v in schema.items() if k not in ("anyOf", "default")}
        schema = {**kept, **own}
    return {key: without_null_unions(value) for key, value in schema.items()}


def with_words(schema: Any, keyword: str, inputs: dict[str, tuple[str, ...]]) -> Any:
    """Add ``enum`` or ``examples`` to the named inputs, at every depth. Returns a new schema."""
    if isinstance(schema, list):
        return [with_words(item, keyword, inputs) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {key: with_words(value, keyword, inputs) for key, value in schema.items()}
    properties = out.get("properties")
    if isinstance(properties, dict):
        for name, words in inputs.items():
            if isinstance(properties.get(name), dict):
                properties[name] = {**properties[name], keyword: list(words)}
    return out


def listed_schema(name: str, schema: Any) -> Any:
    """One tool's input schema as the tool list shows it."""
    shown = with_words(without_null_unions(schema), "enum", CHOICES.get(name, {}))
    return with_words(shown, "examples", EXAMPLES.get(name, {}))


class CompactToolList(Middleware):
    async def on_list_tools(self, context, call_next):
        return [
            tool.model_copy(
                update={
                    "output_schema": None,
                    "parameters": listed_schema(tool.name, tool.parameters),
                }
            )
            for tool in await call_next(context)
        ]
