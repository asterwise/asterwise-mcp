"""The reading in asterwise_get_natal_chart: what the birth chart does not work out is left out, the rest is kept."""
from __future__ import annotations

import copy

import pytest
from fastmcp import Client

import client as client_mod
from context import set_request_api_key
from server import mcp

ENTRY = {
    "planet": "Sun", "house": 12, "placement_outlook": "mixed", "modern_text": "The Sun works quietly.", "is_retrograde": False,
    "retrograde_note": None, "dasha_active": False, "dasha_note": None, "bhavesh_phala": [{"lord_house": 1, "modern": "You can do much in quiet."}],
}
ANSWER = {"success": True, "data": {"planets": [{"planet": "Sun", "sign": "Karka", "house": 12}], "interpretation": [ENTRY]}}


class Upstream:
    async def open(self) -> None: ...

    async def close(self) -> None: ...

    async def post(self, *_args, **_kwargs):
        return copy.deepcopy(ANSWER)


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["markdown", "json"])
async def test_no_answer_about_the_running_dasha(fmt: str) -> None:
    client_mod._client_singleton = Upstream()
    set_request_api_key("aw_test_key_0123456789")
    birth = {"date": "1990-05-15", "time": "10:00", "lat": 28.6139, "lon": 77.209, "timezone": "Asia/Kolkata"}
    try:
        async with Client(mcp) as c:
            result = await c.call_tool("asterwise_get_natal_chart", {"birth": birth, "include_interpretation": True, "response_format": fmt})
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None
    text = result.content[0].text
    assert "dasha" not in text.lower()
    for kept in ("The Sun works quietly.", "You can do much in quiet.", "mixed", "etrograde"):
        assert kept in text
