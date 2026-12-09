"""Sentry for the MCP server.

Reports into the same Sentry project as asterwise-api, tagged
``component:mcp``; the httpx integration propagates the trace to the API, so
a tool call and the API request it made sit in one trace.

What is sent:
- Tool crashes (unexpected exceptions) and upstream API failures that
  survived the retries (5xx, timeouts, connection errors), once each, tagged
  with the tool, the MCP client (Claude, Cursor, ...), the upstream status
  and the API's request id.
- 20% of /mcp and OAuth transactions; health checks, discovery documents,
  OPTIONS and HEAD are not traced.

What is never sent:
- Request bodies: JSON-RPC bodies carry the tool arguments, which are birth
  data (max_request_body_size="never").
- Stack-frame variables (include_local_variables=False): tool arguments and
  keys sit in them under any name.
- Query values, on errors and transactions; query strings of the calls this
  server makes to the API (GET tools put birth data and phone numbers
  there) in spans and breadcrumbs.
- Request headers outside SAFE_HEADERS (credentials, cookies, client IPs).
- Extras and breadcrumb data under SCRUB_DENYLIST keys.
- Client input errors (4xx from the API, invalid parameters, arguments
  that fail the tool's schema, unknown tools).

One reporter for tool calls: tool_guard (runtime.py) decides what is a real
failure and reports it once. Two other channels see every failed tool call
and would report it again, input errors included: FastMCP logs "Error calling
tool" with logger.exception (the logging integration turns that into an
event), and the SDK's auto-enabled MCP integration captures whatever the tool
handler raised. _before_send drops their events when the exception chain is a
client input error or a failure tool_guard already reported; anything else
(a crash outside tool_guard) still gets through.
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("asterwise_mcp.observability")

# Stdout-only logger for lines that sit next to an explicit capture.
HANDLED_LOGGER_NAME = "asterwise_mcp.handled"

SCRUB_DENYLIST: list[str] = [
    "password", "passwd", "secret", "api_key", "apikey", "auth", "credentials",
    "token", "session", "cookie", "authorization", "x_api_key",
    "access_token", "refresh_token", "client_secret", "code_verifier", "code",
    "email", "name", "full_name", "phone", "mobile", "vehicle_number", "business_name",
    "birth", "birth_data", "date", "time", "datetime", "dob", "place", "city",
    "location", "latitude", "longitude", "lat", "lon", "lng", "birth_lat", "birth_lon",
    "person1", "person2", "partner", "boy", "girl", "arguments", "params", "body", "json",
]

# Request headers kept on events; every other header is dropped.
SAFE_HEADERS = frozenset({
    "accept", "accept-encoding", "content-length", "content-type", "host",
    "user-agent", "mcp-protocol-version", "mcp-session-id", "x-request-id",
})
FILTERED = "[Filtered]"

_URL_DATA_KEYS = ("url", "http.url", "http.request.url")
_QUERY_DATA_KEYS = ("http.query", "http.fragment", "url.query")


def strip_query(url: Any) -> Any:
    if not isinstance(url, str):
        return url
    return url.split("?", 1)[0].split("#", 1)[0]


def _mask_query_string(qs: Any) -> Any:
    """Keys stay (they show what a request carried); values never do."""
    if not isinstance(qs, str) or not qs:
        return qs
    from urllib.parse import parse_qsl, urlencode

    return urlencode([(k, FILTERED) for k, _ in parse_qsl(qs, keep_blank_values=True)])


def _scrub_url_data(data: Any) -> None:
    if not isinstance(data, dict):
        return
    for key in _URL_DATA_KEYS:
        if key in data:
            data[key] = strip_query(data[key])
    for key in _QUERY_DATA_KEYS:
        data.pop(key, None)


def scrub_request(event: dict[str, Any]) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
        request.pop("env", None)
        if "query_string" in request:
            request["query_string"] = _mask_query_string(request["query_string"])
        if "url" in request:
            request["url"] = strip_query(request["url"])
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                k: v for k, v in headers.items()
                if isinstance(k, str) and k.lower() in SAFE_HEADERS
            }
    return event


def scrub_transaction(event: dict[str, Any], hint: Any = None) -> dict[str, Any]:
    scrub_request(event)
    for span in event.get("spans") or []:
        if isinstance(span, dict):
            _scrub_url_data(span.get("data"))
            description = span.get("description")
            if isinstance(description, str) and "?" in description:
                span["description"] = strip_query(description)
    trace = (event.get("contexts") or {}).get("trace")
    if isinstance(trace, dict):
        _scrub_url_data(trace.get("data"))
    return event


def scrub_breadcrumb(crumb: dict[str, Any], hint: Any = None) -> dict[str, Any]:
    _scrub_url_data(crumb.get("data"))
    if isinstance(crumb.get("message"), str) and "?" in crumb["message"]:
        crumb["message"] = strip_query(crumb["message"])
    return crumb


# Tag on the events capture_tool_failure sends; _before_send keeps them.
REPORTER_TAG = "reporter"
_TOOL_GUARD = "tool_guard"
# Set on an exception once capture_tool_failure has reported it.
_REPORTED_ATTR = "_asterwise_sentry_reported"


def _exception_chain(exc: BaseException | None) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen and len(chain) < 20:
        seen.add(id(exc))
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__
    return chain


def is_client_input_error(exc: BaseException) -> bool:
    """True for errors the caller has to fix; nothing on our side failed."""
    from fastmcp.exceptions import NotFoundError
    from fastmcp.exceptions import ValidationError as ToolArgumentsError
    from mcp.shared.exceptions import McpError
    from mcp.types import INVALID_PARAMS
    from pydantic import ValidationError

    from errors import AsterwiseAPIError, AuthError

    if isinstance(exc, McpError):
        return exc.error.code == INVALID_PARAMS
    if isinstance(exc, AsterwiseAPIError):
        # 4xx: bad input, auth, rate limit. No status means the API could not
        # be read at all, which is ours to look at.
        return exc.status_code is not None and exc.status_code < 500
    return isinstance(exc, (AuthError, ToolArgumentsError, ValidationError, NotFoundError))


def _exc_from_hint(hint: Any) -> BaseException | None:
    if not isinstance(hint, dict):
        return None
    exc_info = hint.get("exc_info")
    if isinstance(exc_info, tuple) and len(exc_info) == 3 and isinstance(exc_info[1], BaseException):
        return exc_info[1]
    return None


# The MCP SDK logs "Error in standalone SSE writer" with a traceback whenever a
# client hangs up its GET stream (Codex does it on every reconnect): the
# stream's memory channel is closed under the writer. Nothing failed, and
# Sentry kept the issue (ASTERWISE-API-39) open with a new event each week.
_SDK_STREAM_LOGGER = "mcp.server.streamable_http"


def _is_client_hangup(event: dict[str, Any], chain: list[BaseException]) -> bool:
    from anyio import BrokenResourceError, ClosedResourceError

    return event.get("logger") == _SDK_STREAM_LOGGER and any(
        isinstance(exc, (ClosedResourceError, BrokenResourceError)) for exc in chain
    )


def _is_noise(event: dict[str, Any], hint: Any) -> bool:
    if (event.get("tags") or {}).get(REPORTER_TAG) == _TOOL_GUARD:
        return False
    chain = _exception_chain(_exc_from_hint(hint))
    if _is_client_hangup(event, chain):
        return True
    return any(
        getattr(exc, _REPORTED_ATTR, False) or is_client_input_error(exc) for exc in chain
    )


def _before_send(event: dict[str, Any], hint: Any = None) -> dict[str, Any] | None:
    if _is_noise(event, hint):
        return None
    return scrub_request(event)


_UNTRACED_PREFIXES = ("/health", "/.well-known/", "/robots.txt", "/favicon.ico", "/server-card")
TRACES_SAMPLE_RATE = 0.2

_enabled = False


def sentry_enabled() -> bool:
    return _enabled


def traces_sampler(ctx: dict[str, Any]) -> float:
    parent = ctx.get("parent_sampled")
    if parent is not None:
        return float(parent)
    scope = ctx.get("asgi_scope") or {}
    path = scope.get("path", "") if isinstance(scope, dict) else ""
    method = scope.get("method") if isinstance(scope, dict) else None
    if method in ("OPTIONS", "HEAD") or path.startswith(_UNTRACED_PREFIXES):
        return 0.0
    return TRACES_SAMPLE_RATE


def init_sentry() -> bool:
    """Initialise Sentry when SENTRY_DSN is set. Safe to call more than once."""
    global _enabled
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn or _enabled:
        return _enabled

    import sentry_sdk
    from sentry_sdk.integrations.logging import ignore_logger
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.scrubber import EventScrubber

    sentry_sdk.init(
        dsn=dsn,
        environment=os.getenv("SENTRY_ENVIRONMENT", "production"),
        release=os.getenv("RAILWAY_GIT_COMMIT_SHA") or None,
        integrations=[
            # Tool errors are reported explicitly with tags; nothing here
            # raises HTTPException(5xx) that the SDK should capture itself.
            StarletteIntegration(failed_request_status_codes=set()),
        ],
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        event_scrubber=EventScrubber(denylist=SCRUB_DENYLIST, recursive=True),
        before_send=_before_send,
        before_send_transaction=scrub_transaction,
        before_breadcrumb=scrub_breadcrumb,
        traces_sampler=traces_sampler,
        max_breadcrumbs=50,
    )
    sentry_sdk.set_tag("component", "mcp")
    ignore_logger(HANDLED_LOGGER_NAME)
    _enabled = True
    return True


def wrap_asgi(app: Any) -> Any:
    """Outermost ASGI wrapper: one isolation scope and transaction per request.

    The served app is a plain ASGI composition (CORS -> security headers ->
    auth -> dispatch), which the Starlette integration does not wrap.
    """
    if not _enabled:
        return app
    from sentry_sdk.integrations.asgi import SentryAsgiMiddleware

    # "url": the default names each transaction after an endpoint that plain
    # ASGI apps do not have ("<unlabeled transaction>").
    return SentryAsgiMiddleware(app, transaction_style="url")


def tag_request(**tags: Any) -> None:
    """Tags on the current request's scope (inherited by tool captures)."""
    if not _enabled:
        return
    import sentry_sdk

    for key, value in tags.items():
        if value is not None:
            sentry_sdk.set_tag(key, str(value)[:200])


def capture_tool_failure(tool: str, exc: BaseException, **tags: Any) -> None:
    """One Sentry event for a tool call that failed on our side."""
    if not _enabled:
        return
    import sentry_sdk

    with sentry_sdk.new_scope() as scope:
        scope.set_tag(REPORTER_TAG, _TOOL_GUARD)
        scope.set_tag("tool", tool)
        for key, value in tags.items():
            if value is not None:
                scope.set_tag(key, str(value)[:200])
        status = tags.get("upstream_status")
        # Upstream failures group by tool and status; crashes by stack trace.
        if status is not None or tags.get("failure") == "upstream":
            scope.fingerprint = ["mcp-upstream", tool, str(status or type(exc).__name__)]
        sentry_sdk.capture_exception(exc)
    try:
        setattr(exc, _REPORTED_ATTR, True)
    except (AttributeError, TypeError):  # exceptions with __slots__
        pass
