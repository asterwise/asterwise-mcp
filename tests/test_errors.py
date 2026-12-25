"""HTTP error message mapping."""

from __future__ import annotations

import pytest
from errors import map_http_status_to_message, name_tools_for_routes


def test_422_includes_detail() -> None:
    m = map_http_status_to_message(422, "bad field")
    assert "422" in m or "Invalid parameters" in m
    assert "bad field" in m


def test_422_domain_error_does_not_blame_the_input() -> None:
    m = map_http_status_to_message(
        422, "Sunrise could not be calculated (polar night)", "sun_calculation_failed"
    )
    assert "polar night" in m
    assert "Fix the field" not in m


def test_422_input_error_keeps_the_fix_hint() -> None:
    m = map_http_status_to_message(422, "date: invalid", "validation_error")
    assert "Fix the field" in m


def test_unknown_status_with_detail() -> None:
    m = map_http_status_to_message(418, "teapot")
    assert "418" in m
    assert "teapot" in m


def test_unknown_status_no_detail() -> None:
    m = map_http_status_to_message(418, None)
    assert "418" in m


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("Card 'x' not found. Use GET /v1/tarot/cards to see all valid card IDs.",
         "Card 'x' not found. Use asterwise_get_tarot_cards to see all valid card IDs."),
        ("Symbol 'x' not found. Search with GET /v1/dreams/symbols?q=…",
         "Symbol 'x' not found. Search with asterwise_get_dream_symbols"),
        ("Crystal 'x' not found. Use GET /v1/crystals to see all available crystals.",
         "Crystal 'x' not found. Use asterwise_get_crystals to see all available crystals."),
        ("it is reported by /v1/astro/matchmaking, not for a single chart.",
         "it is reported by asterwise_get_compatibility, not for a single chart."),
        ("Significations are ids from /v1/western/significations.",
         "Significations are ids from asterwise_get_western_significations."),
        # A longer route is a different endpoint and stays as written.
        ("See /v1/crystals/recommend and /v1/astro/natal-chart.", "See /v1/crystals/recommend and /v1/astro/natal-chart."),
    ],
)
def test_a_mentioned_route_reads_as_the_tool(said, read):
    assert name_tools_for_routes(said) == read


def test_error_messages_name_the_tool_to_use():
    msg = map_http_status_to_message(404, "Card 'x' not found. Use GET /v1/tarot/cards to see all valid card IDs.")
    assert "asterwise_get_tarot_cards" in msg and "/v1/" not in msg


async def test_every_tool_named_for_a_route_exists():
    from errors import _ROUTE_TOOLS
    from server import mcp

    assert set(_ROUTE_TOOLS.values()) <= {t.name for t in await mcp.list_tools()}
