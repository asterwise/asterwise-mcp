"""A chat keeps working after a quiet hour or a deploy: no request needs a session."""

from contextlib import asynccontextmanager

import httpx
import pytest

import server as srv

HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "X-API-Key": "aw_test_key",
}
OLD_SESSION = {"Mcp-Session-Id": "0123456789abcdef0123456789abcdef"}
INITIALIZE = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "claude-code", "version": "2"},
}


def _message(method, params=None):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}


@asynccontextmanager
async def running_server():
    """The deployed app, started and stopped like one deploy."""
    async with srv._mcp_asgi.router.lifespan_context(srv._mcp_asgi):
        transport = httpx.ASGITransport(app=srv.APIKeyASGIWrapper(srv._mcp_asgi))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            yield client


@pytest.mark.asyncio
async def test_a_chat_survives_a_restart():
    async with running_server() as http:
        first = await http.post("/mcp", json=_message("initialize", INITIALIZE), headers=HEADERS)
        assert first.status_code == 200
        assert "mcp-session-id" not in first.headers
    async with running_server() as http:
        again = await http.post("/mcp", json=_message("tools/list"), headers=HEADERS)
        assert again.status_code == 200 and "asterwise_get_natal_chart" in again.text


@pytest.mark.asyncio
@pytest.mark.parametrize("session", [{}, OLD_SESSION], ids=["no session", "old session"])
async def test_a_tool_call_needs_no_session(session):
    call = _message("tools/call", {"name": "asterwise_no_such_tool", "arguments": {}})
    async with running_server() as http:
        answer = await http.post("/mcp", json=call, headers=HEADERS | session)
    # The call reaches the tools (which do not know this name) instead of a 400 or 404.
    assert answer.status_code == 200 and "asterwise_no_such_tool" in answer.text


@pytest.mark.asyncio
async def test_there_is_no_stream_to_open():
    async with running_server() as http:
        signed_in = await http.get("/mcp", headers=HEADERS)
        anonymous = await http.get("/mcp", headers={"Accept": "text/event-stream"})
    assert signed_in.status_code == 405
    # Cursor starts its sign-in from this answer.
    assert anonymous.status_code == 401 and "WWW-Authenticate" in anonymous.headers


@pytest.mark.parametrize(
    ("user_agent", "name", "version"),
    [
        ("claude-code/2.1.0 (cli)", "claude-code", "2.1.0"),
        ("Claude-User", "Claude-User", None),
        ("", None, None),
        (None, None, None),
    ],
)
def test_the_app_is_named_from_its_user_agent(user_agent, name, version):
    app = srv._user_agent_client(user_agent)
    assert (app["client_name"], app["client_version"]) == (name, version)
