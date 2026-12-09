"""What the MCP server reports to Sentry, and what it tells the API."""

from __future__ import annotations

import logging
import uuid
from unittest.mock import patch

import httpx
import pytest
import sentry_sdk
from mcp.shared.exceptions import McpError
from sentry_sdk.transport import Transport

import observability
import runtime
from client import AsterwiseClient
from errors import AsterwiseAPIError

# ---- upstream client -------------------------------------------------------


def _client_with(handler) -> AsterwiseClient:
    c = AsterwiseClient()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://api.test")
    c._client = lambda: http  # type: ignore[method-assign]
    return c


@pytest.mark.asyncio
async def test_request_id_sent_upstream_and_carried_on_errors():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["rid"] = request.headers.get("X-Request-ID")
        return httpx.Response(
            500,
            json={"success": False, "error": "internal_error", "message": "boom",
                  "details": [], "request_id": "api-rid-123"},
            headers={"X-Request-ID": "api-rid-123"},
        )

    with pytest.raises(AsterwiseAPIError) as info:
        await _client_with(handler).post("/v1/astro/natal", "aw_key", {})
    assert uuid.UUID(seen["rid"])  # a full UUID the API accepts and tags
    assert info.value.status_code == 500
    assert info.value.api_request_id == "api-rid-123"


@pytest.mark.asyncio
async def test_api_envelope_validation_details_reach_the_model():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={
            "success": False, "error": "validation_error", "message": "Invalid request",
            "details": [{"loc": ["body", "birth", "date"], "msg": "invalid date"}],
            "request_id": "rid-422-abcdef",
        })

    with pytest.raises(AsterwiseAPIError) as info:
        await _client_with(handler).post("/v1/astro/natal", "aw_key", {})
    assert "invalid date" in str(info.value)
    assert "birth.date" in str(info.value)
    assert info.value.status_code == 422


@pytest.mark.asyncio
async def test_route_check_details_keep_the_message_and_field():
    # Route checks send {"field", "issue", "allowed_*"} items, which have no
    # loc/msg; they used to render as empty strings and drop the message.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={
            "success": False, "error": "invalid_request_body",
            "message": "Invalid moon sign: 'foo'. Use English names (e.g. libra, aries).",
            "details": [{"field": "moon_sign", "issue": "invalid_value",
                         "allowed_english": ["aries", "taurus", "gemini"]}],
            "request_id": "rid-422-sign",
        })

    with pytest.raises(AsterwiseAPIError) as info:
        await _client_with(handler).get("/v1/horoscope/daily/foo", "aw_key")
    text = str(info.value)
    assert "Invalid moon sign: 'foo'" in text
    assert "moon_sign: invalid_value (allowed: aries, taurus, gemini)" in text


# ---- tool_guard reporting --------------------------------------------------


async def _run_guarded(exc: BaseException):
    calls = []
    with patch.object(runtime, "capture_tool_failure", lambda tool, e, **kw: calls.append((tool, e, kw))):
        with pytest.raises(McpError):
            async with runtime.tool_guard("asterwise_get_natal_chart"):
                raise exc
    return calls


@pytest.mark.asyncio
async def test_client_errors_are_not_reported():
    assert await _run_guarded(AsterwiseAPIError("bad input", status_code=422)) == []
    assert await _run_guarded(AsterwiseAPIError("rate limited", status_code=429)) == []


@pytest.mark.asyncio
async def test_upstream_5xx_reported_with_status_and_api_request_id():
    (call,) = await _run_guarded(AsterwiseAPIError("down", status_code=503, api_request_id="rid-503-abcdef"))
    tool, _, tags = call
    assert tool == "asterwise_get_natal_chart"
    assert tags == {"failure": "upstream", "upstream_status": 503, "api_request_id": "rid-503-abcdef"}


@pytest.mark.asyncio
async def test_crash_and_timeout_reported_once():
    (crash,) = await _run_guarded(RuntimeError("bug"))
    assert crash[2] == {"failure": "crash", "upstream_status": None}
    (timeout,) = await _run_guarded(httpx.ReadTimeout("slow"))
    assert timeout[2] == {"failure": "upstream", "upstream_status": "timeout"}


# ---- sampling --------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "method", "expected"),
    [
        ("/health", "GET", 0.0),
        ("/.well-known/oauth-protected-resource", "GET", 0.0),
        ("/mcp", "OPTIONS", 0.0),
        ("/mcp", "POST", observability.TRACES_SAMPLE_RATE),
    ],
)
def test_traces_sampler(path, method, expected):
    assert observability.traces_sampler({"asgi_scope": {"path": path, "method": method}}) == expected


# ---- the real SDK ----------------------------------------------------------


class _Capture(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.events = []
        self.raw: list[str] = []

    def capture_envelope(self, envelope):
        self.events += [i.payload.json for i in envelope.items if i.type == "event"]
        self.raw.append(envelope.serialize().decode("utf-8", "replace"))


@pytest.fixture
def live_sentry(monkeypatch):
    transport = _Capture()
    real_init = sentry_sdk.init
    monkeypatch.setenv("SENTRY_DSN", "https://public@o0.ingest.sentry.io/0")
    monkeypatch.setattr(sentry_sdk, "init", lambda *a, **kw: real_init(*a, transport=transport, **kw))
    monkeypatch.setattr(observability, "_enabled", False)
    assert observability.init_sentry()
    yield transport
    real_init()
    monkeypatch.setattr(observability, "_enabled", False)


def test_tool_failure_event_is_tagged_and_scrubbed(live_sentry):
    def call_tool(birth, response_format):
        raise RuntimeError("engine failed")

    try:
        call_tool({"date": "1990-05-17", "latitude": 28.6}, "json")
    except RuntimeError as exc:
        observability.capture_tool_failure(
            "asterwise_get_natal_chart", exc, failure="crash", upstream_status=None,
        )
    sentry_sdk.flush()

    (event,) = live_sentry.events
    assert event["tags"]["tool"] == "asterwise_get_natal_chart"
    assert event["tags"]["component"] == "mcp"
    frames = event["exception"]["values"][0]["stacktrace"]["frames"]
    assert any(f.get("function") == "call_tool" for f in frames)
    # Frame variables are not sent at all: tool arguments sit in them under
    # any name. (Source context lines, i.e. this test's own literal, are code.)
    assert not any("vars" in f for f in frames)
    assert "request" not in event or not event["request"].get("data")


def test_upstream_failures_group_by_tool_and_status(live_sentry):
    for rid in ("rid-a-12345678", "rid-b-12345678"):
        observability.capture_tool_failure(
            "asterwise_get_dasha",
            AsterwiseAPIError(f"down {rid}", status_code=503, api_request_id=rid),
            failure="upstream", upstream_status=503, api_request_id=rid,
        )
    sentry_sdk.flush()

    fingerprints = {tuple(e["fingerprint"]) for e in live_sentry.events}
    assert fingerprints == {("mcp-upstream", "asterwise_get_dasha", "503")}
    assert {e["tags"]["api_request_id"] for e in live_sentry.events} == {"rid-a-12345678", "rid-b-12345678"}


def test_disabled_without_dsn(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(observability, "_enabled", False)
    assert observability.init_sentry() is False
    app = object()
    assert observability.wrap_asgi(app) is app
    observability.tag_request(mcp_client="cursor")  # no-op, no error


@pytest.mark.asyncio
async def test_upstream_call_query_never_reaches_sentry(live_sentry, monkeypatch):
    """GET tools put birth data and phone numbers in the API call's query
    string; the httpx integration records it on spans and breadcrumbs."""
    monkeypatch.setattr(observability, "TRACES_SAMPLE_RATE", 1.0)
    birth_date = "-".join(["1987", "06", "05"])
    phone = "98765" + "43210"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"success": False, "error": "internal_error",
                                         "message": "boom", "details": [], "request_id": "rid-x-12345678"})

    client = AsterwiseClient()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://api.test")
    client._client = lambda: http  # type: ignore[method-assign]
    monkeypatch.setattr("client.BASE_DELAY", 0, raising=False)
    monkeypatch.setattr("client.MAX_DELAY", 0, raising=False)

    with sentry_sdk.start_transaction(name="tools/call", op="mcp.tool"):
        try:
            await client.get("/v1/numerology/life-path", "aw_key", params={"date": birth_date, "number": phone})
        except AsterwiseAPIError as exc:
            observability.capture_tool_failure("asterwise_get_life_path", exc, failure="upstream", upstream_status=500)
    sentry_sdk.flush()

    sent = "\n".join(live_sentry.raw)
    assert "life-path" in sent  # the call itself was recorded
    assert birth_date not in sent
    assert phone not in sent


def test_frame_variables_are_never_sent(live_sentry):
    assert sentry_sdk.get_client().options["include_local_variables"] is False


@pytest.mark.asyncio
async def test_polar_kp_refusal_is_sky_side_not_a_field_to_fix():
    """KP inside the polar circles: validation_error, but the details say the
    input format is fine (API round 2, 2026-10-08)."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={
            "success": False, "error": "validation_error",
            "message": (
                "The birth details are valid; this is not an input-format problem. "
                "KP needs Placidus house cusps, which do not exist at this latitude "
                "for this birth date and time (inside the polar circles, beyond about "
                "66.5° north or south). KP charts and significators cannot be calculated here."
            ),
            "details": [{
                "loc": ["body", "latitude"],
                "msg": "No Placidus house cusps exist at this latitude for this date and time; the input itself is valid.",
                "type": "no_quadrant_houses_at_this_latitude",
                "field": "latitude",
                "issue": "no_quadrant_houses_at_this_latitude",
                "input_format_ok": True,
                "house_system": "placidus",
            }],
            "request_id": "rid-422-polar",
        })

    with pytest.raises(AsterwiseAPIError) as info:
        await _client_with(handler).post("/v1/astro/kp/chart", "aw_key", {})
    text = str(info.value)
    assert "Fix the field" not in text
    assert "The inputs are well-formed" in text
    assert "cannot be calculated here" in text


def test_sky_side_details_need_the_issue_or_input_format_ok():
    from errors import details_are_sky_side

    assert details_are_sky_side([{"issue": "no_quadrant_houses_at_this_latitude"}])
    assert details_are_sky_side([{"field": "x", "input_format_ok": True}])
    assert not details_are_sky_side([{"field": "date", "issue": "invalid_value"}])
    assert not details_are_sky_side([{"input_format_ok": False}])
    assert not details_are_sky_side("latitude")
    assert not details_are_sky_side(None)


# ---- one report per real failure, none for input errors -------------------
# Each failed tool call is seen by three channels: tool_guard's explicit
# capture, FastMCP's logger.exception("Error calling tool") and the SDK's MCP
# integration. Driven through the real FastMCP server so all three run.


class _RaisingUpstream:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, path, api_key, params=None, *, timeout=10.0):
        raise self.exc

    async def post(self, path, api_key, body, *, timeout=20.0):
        raise self.exc


async def _call_tool_through_server(name: str, args: dict, upstream) -> None:
    import client as client_mod
    from context import set_request_api_key
    from fastmcp import Client
    from server import mcp

    client_mod._client_singleton = upstream
    set_request_api_key("aw_test_key_0123456789")
    try:
        async with Client(mcp) as c:
            result = await c.call_tool(name, args, raise_on_error=False)
        assert result.is_error
    finally:
        set_request_api_key(None)
        client_mod._client_singleton = None


_NATAL_ARGS = {"birth": {"date": "1990-06-15", "time": "14:30", "lat": 19.076,
                         "lon": 72.8777, "timezone": "Asia/Kolkata"}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "args", "exc"),
    [
        ("asterwise_get_tarot_card", {"card_id": "eleven-of-cups"},
         AsterwiseAPIError("Card 'eleven-of-cups' not found.", status_code=404)),
        ("asterwise_get_natal_chart", _NATAL_ARGS,
         AsterwiseAPIError("timezone must be a valid IANA timezone", status_code=422)),
        ("asterwise_get_natal_chart", _NATAL_ARGS,
         AsterwiseAPIError("rate limited", status_code=429)),
        # Arguments the tool's schema rejects never reach upstream.
        ("asterwise_get_natal_chart", {**_NATAL_ARGS, "transit_date": "2026-10-09"}, None),
        ("asterwise_get_natal_chart",
         {"birth": {**_NATAL_ARGS["birth"], "time": "25:61"}}, None),
    ],
    ids=["upstream-404", "upstream-422", "upstream-429", "unknown-argument", "bad-time"],
)
async def test_input_errors_send_no_event(live_sentry, name, args, exc):
    await _call_tool_through_server(name, args, _RaisingUpstream(exc or RuntimeError("unreached")))
    sentry_sdk.flush()
    assert live_sentry.events == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "failure"),
    [
        (AsterwiseAPIError("down", status_code=503, api_request_id="rid-503-abcdef"), "upstream"),
        (RuntimeError("engine bug"), "crash"),
        (httpx.ReadTimeout("slow"), "upstream"),
    ],
    ids=["upstream-503", "crash", "timeout"],
)
async def test_real_failures_send_exactly_one_tagged_event(live_sentry, exc, failure):
    await _call_tool_through_server("asterwise_get_natal_chart", _NATAL_ARGS, _RaisingUpstream(exc))
    sentry_sdk.flush()
    (event,) = live_sentry.events
    assert event["tags"]["tool"] == "asterwise_get_natal_chart"
    assert event["tags"]["failure"] == failure


def test_crash_outside_tool_guard_is_still_reported(live_sentry):
    try:
        raise RuntimeError("bug in a route")
    except RuntimeError:
        logging.getLogger("fastmcp.server.server").exception("Error calling tool 'x'")
    sentry_sdk.flush()
    assert len(live_sentry.events) == 1


def test_crash_after_handling_an_input_error_is_reported(live_sentry):
    # tool_guard's own capture is kept even when the chain holds a 4xx.
    try:
        try:
            raise AsterwiseAPIError("not found", status_code=404)
        except AsterwiseAPIError:
            raise RuntimeError("fallback crashed")
    except RuntimeError as exc:
        observability.capture_tool_failure("asterwise_get_dasha", exc, failure="crash")
    sentry_sdk.flush()
    assert len(live_sentry.events) == 1


def test_client_hangup_on_the_sse_stream_is_not_reported(live_sentry):
    import anyio

    try:
        raise anyio.ClosedResourceError
    except anyio.ClosedResourceError:
        logging.getLogger("mcp.server.streamable_http").exception("Error in standalone SSE writer")
    sentry_sdk.flush()
    assert live_sentry.events == []


def test_other_errors_from_the_sdk_stream_logger_are_still_reported(live_sentry):
    try:
        raise RuntimeError("bug in the transport")
    except RuntimeError:
        logging.getLogger("mcp.server.streamable_http").exception("Error in standalone SSE writer")
    sentry_sdk.flush()
    assert len(live_sentry.events) == 1
