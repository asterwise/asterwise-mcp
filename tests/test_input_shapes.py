"""Details that are right but sent in a slightly different form reach the tool."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastmcp import Client

import server
from errors import AsterwiseAPIError
from input_shapes import tidy_arguments

PLACE = {"date": "2026-12-30", "lat": 28.61, "lon": 77.2, "timezone": "Asia/Kolkata"}
LONG_NAMES = {"date": "2026-12-30", "latitude": 28.61, "longitude": 77.2, "timezone": "Asia/Kolkata"}
NEEDS_KEY = "No API key provided"


async def _call(tool: str, arguments: dict) -> str:
    async with Client(server.mcp) as client:
        result = await client.call_tool(tool, arguments, raise_on_error=False)
    return result.content[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"location": PLACE},
        PLACE,
        LONG_NAMES,
        {"location": LONG_NAMES},
        {"location": json.dumps(PLACE)},
        {"location": PLACE, "response_format": "json"},
    ],
)
async def test_same_details_in_another_form_are_accepted(arguments):
    assert NEEDS_KEY in await _call("asterwise_get_hora", arguments)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        ({"location": {**PLACE, "time": "10:41"}}, "location.time is not an input"),
        ({"location": {"date": "2026-12-30", "city": "Delhi"}}, "location.lat is missing"),
        ({**PLACE, "city": "Delhi"}, "location is missing"),
        ({"location": "Delhi"}, "location"),
    ],
)
async def test_what_the_tool_cannot_know_is_still_refused(arguments, says):
    text = await _call("asterwise_get_hora", arguments)
    assert NEEDS_KEY not in text and says in text


@pytest.mark.asyncio
async def test_two_people_are_never_mixed_up():
    text = await _call("asterwise_get_compatibility", {**PLACE, "time": "10:00"})
    assert NEEDS_KEY not in text


def test_a_given_value_is_never_replaced():
    schema = {"properties": {"p": {"$ref": "#/$defs/P"}}, "$defs": {"P": {"properties": {"lat": {}, "lon": {}}}}}
    both = {"p": {"lat": 1, "latitude": 2, "lon": 3}}
    assert tidy_arguments(both, schema) == both
    assert tidy_arguments({"p": {"lat": 1, "longitude": 3}}, schema) == {"p": {"lat": 1, "lon": 3}}


@pytest.mark.asyncio
async def test_every_tool_keeps_its_own_correct_input():
    """The form each tool asks for passes through unchanged."""
    for tool in await server.mcp.list_tools():
        fields = (tool.parameters or {}).get("properties", {})
        example = {name: {} for name in fields}
        assert tidy_arguments(example, tool.parameters) == example, tool.name


@pytest.mark.asyncio
@pytest.mark.parametrize("response_format", ["markdown", "json"])
async def test_a_place_that_is_not_found_is_an_answer(monkeypatch, response_format):
    monkeypatch.setenv("ASTERWISE_API_KEY", "aw_test_key")
    missing = AsterwiseAPIError("No locations found.", status_code=404, error_code="city_not_found")
    api = MagicMock(get=AsyncMock(side_effect=missing))
    with patch("tools.panchanga_ext.get_client", return_value=api):
        async with Client(server.mcp) as client:
            result = await client.call_tool(
                "asterwise_geocode",
                {"query": "Qqzzxville", "country": "in", "response_format": response_format},
                raise_on_error=False,
            )
    assert not result.is_error
    assert "No place found for 'Qqzzxville'" in result.content[0].text


@pytest.mark.asyncio
async def test_a_whole_state_is_answered_with_the_example_city_of_the_api(monkeypatch):
    monkeypatch.setenv("ASTERWISE_API_KEY", "aw_test_key")
    said = ("The query names a whole state, province or country, not a city or town. "
            "Please name the city or town as well, for example 'Ludhiana, Punjab, India'.")
    api = MagicMock(get=AsyncMock(side_effect=AsterwiseAPIError(said, status_code=404, error_code="city_not_found")))
    with patch("tools.panchanga_ext.get_client", return_value=api):
        async with Client(server.mcp) as client:
            result = await client.call_tool("asterwise_geocode", {"query": "Punjab"}, raise_on_error=False)
    text = result.content[0].text
    assert "'Punjab' is a whole state, province or country" in text and "for example 'Ludhiana, Punjab, India'." in text
    assert "Check the spelling" not in text
