"""Asterwise MCP server — streamable HTTP, OAuth, health, structured logs."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from urllib.parse import urlparse
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from auth import forwarded_client_ip_headers
from client_address import caller_ip as visitor_ip
from context import DEFAULT_LIMIT_WAIT, set_request_api_key, set_request_client_ip, set_request_limit_wait
from middleware.body_limit import BodyLimitASGIWrapper
from middleware.security_headers import SecurityHeadersASGIWrapper

load_dotenv()

from logging_config import configure_logging

configure_logging()

from observability import init_sentry, tag_request, wrap_asgi  # noqa: E402

init_sentry()

from auth import TOKEN_TTL, create_token, looks_like_jwt, resolve_bearer_token
from client import get_client
from errors import AsterwiseAPIError
from input_errors import ReadableInputErrors
from input_shapes import TidyInputs
from tool_list import CompactToolList
from tools import (
    angel_numbers, crystals, dasha, dreams, horoscope, matchmaking, natal,
    numerology, numerology_gaps, panchanga, panchanga_ext, tarot, vedic_reference,
    varshaphal, western, yoga_dosha,
    factors,
)

logger = logging.getLogger("asterwise_mcp.server")

# Returned when Content-Type is JSON but the body is not valid JSON (OAuth invalid_request).
_JSON_BODY_PARSE_FAILED = object()


def _is_json_content_type(content_type: str) -> bool:
    base = content_type.lower().split(";")[0].strip()
    return base == "application/json" or base.endswith("+json")


async def _parse_request_body(request: Request) -> Any:
    """Parse request body as form-encoded or JSON (dict, or JSON list for caller to reject)."""
    content_type = request.headers.get("content-type", "").lower().split(";")[0].strip()

    if content_type == "application/x-www-form-urlencoded":
        form = await request.form()
        return {str(k): str(v) for k, v in form.items()}

    if _is_json_content_type(content_type):
        try:
            body = await request.json()
            if isinstance(body, dict):
                return body
            return body
        except Exception:
            return _JSON_BODY_PARSE_FAILED

    try:
        body = await request.json()
        if isinstance(body, dict):
            return body
        return body
    except Exception:
        pass

    try:
        form = await request.form()
        if form:
            return {str(k): str(v) for k, v in form.items()}
    except Exception:
        pass

    return {}


# Public routes (no API key / Bearer required). OAuth discovery and token endpoints.
EXEMPT_PATHS = frozenset(
    {
        "/",
        "/health",
        "/robots.txt",
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-authorization-server/mcp",
        "/.well-known/openid-configuration",
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/glama.json",
        "/.well-known/mcp/server-card.json",
        "/.well-known/openai-apps-challenge",
        "/authorize",
        "/token",
        "/register",
        "/oauth/register",
        "/oauth/token",
        "/oauth/revoke",
        "/oauth/authorize",
    }
)

_WWW_AUTHENTICATE_MCP = (
    'Bearer realm="Asterwise MCP", '
    'resource_metadata="https://mcp.asterwise.com/.well-known/oauth-protected-resource"'
)

# Lazy authentication (MCP authorization spec, "Required when the server asks"):
# a client may open a session and read the tool catalogue without credentials;
# only tools/call and the other data-bearing methods need a key. Tool
# descriptions are already public through the static server card, so nothing
# new is exposed, and directory scanners (Glama, Smithery) can inspect the
# server without an OAuth round trip.
MCP_PATH = "/mcp"
PUBLIC_MCP_METHODS = frozenset(
    {
        "initialize",
        "notifications/initialized",
        "ping",
        "tools/list",
        "prompts/list",
        "resources/list",
        "resources/templates/list",
    }
)
_PUBLIC_MCP_BODY_LIMIT = 64 * 1024

# Clients that decide whether to sign in from the initialize response alone.
# If initialize succeeds anonymously they never start OAuth: Cursor then hits
# the 401 on its GET stream and sticks at "Error - Unauthorized", and
# `cursor-agent mcp login` reports success without a token. They get the 401
# challenge on initialize, like any server without lazy auth. Matched on
# clientInfo.name, lowercased: "cursor-vscode" (IDE) and "cursor" (CLI).
#
# Claude too: every tool here needs an account, so a person who connected
# without signing in only saw the first question fail. Asked at the start, Claude
# shows its Connect button before it offers the tools.
OAUTH_ON_INITIALIZE_CLIENTS = frozenset({"cursor", "cursor-vscode", "anthropic/claudeai", "claude-code"})

# Claude waits 240 seconds for a tool (claude.com/docs/connectors/building), so a
# call over the per-minute limit can wait for the next minutes instead of failing.
_LIMIT_WAIT = {"anthropic/claudeai": 125.0, "claude-user": 125.0, "claude-code": 125.0}


def _requires_oauth_on_initialize(msg: dict) -> bool:
    if msg.get("method") != "initialize":
        return False
    params = msg.get("params")
    info = params.get("clientInfo") if isinstance(params, dict) else None
    name = info.get("name") if isinstance(info, dict) else None
    return isinstance(name, str) and name.strip().lower() in OAUTH_ON_INITIALIZE_CLIENTS


def _public_mcp_methods_only(body: bytes) -> bool:
    """True when every JSON-RPC message in ``body`` is a public method.

    Fails closed: unparsable bodies, oversized bodies, batches that mix in a
    tools/call, or messages without a method all return False. So does an
    initialize from a client in OAUTH_ON_INITIALIZE_CLIENTS.
    """
    if not body or len(body) > _PUBLIC_MCP_BODY_LIMIT:
        return False
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    messages = parsed if isinstance(parsed, list) else [parsed]
    if not messages:
        return False
    for msg in messages:
        if not isinstance(msg, dict):
            return False
        method = msg.get("method")
        if not isinstance(method, str) or method not in PUBLIC_MCP_METHODS:
            return False
        if _requires_oauth_on_initialize(msg):
            return False
    return True


def _mcp_messages(body: bytes) -> list[dict]:
    """JSON-RPC messages in ``body`` for logging; [] when it is not parsable."""
    if not body or len(body) > _PUBLIC_MCP_BODY_LIMIT:
        return []
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return []
    messages = parsed if isinstance(parsed, list) else [parsed]
    return [m for m in messages if isinstance(m, dict)]


def _clip(value: Any, limit: int = 100) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _initialize_client(messages: list[dict]) -> dict[str, str | None] | None:
    """clientInfo name/version and protocol version from an initialize request."""
    for msg in messages:
        if msg.get("method") != "initialize":
            continue
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        return {
            "client_name": _clip(info.get("name")),
            "client_version": _clip(info.get("version")),
            "protocol_version": _clip(params.get("protocolVersion"), 32),
        }
    return None


def _user_agent_client(user_agent: str | None) -> dict[str, str | None]:
    """The app behind a request that is not an initialize, from its User-Agent.

    The server keeps no sessions, so only initialize carries clientInfo. The
    first product token ("claude-code/2.1.0 (cli)") names the app on the rest.
    """
    first = (_clip(user_agent, 200) or "").split(" ", 1)[0]
    name, _, version = first.partition("/")
    return {
        "client_name": _clip(name),
        "client_version": _clip(version),
        "protocol_version": None,
    }


def _replaying_receive(replay: list[dict], receive: Receive) -> Receive:
    queue = list(replay)

    async def _receive() -> dict:
        if queue:
            return queue.pop(0)
        return await receive()

    return _receive


async def _read_body(receive: Receive) -> tuple[bytes, list[dict]]:
    """Drain the request body, returning it and the raw messages to replay."""
    chunks: list[bytes] = []
    messages: list[dict] = []
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":
            break
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(chunks), messages


class APIKeyASGIWrapper:
    """Bearer / X-API-Key → ContextVar; 401 when required auth is missing (pure ASGI)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def _log_initialize(
        send: Send,
        client: dict[str, str | None],
        hdr: Headers,
        *,
        authenticated: bool,
    ) -> Send:
        """Wrap ``send`` to log one ``mcp_client_initialize`` line with the outcome.

        Which clients connect, and whether with credentials, is how a client
        that never starts OAuth (Cursor before e748e45) shows up in the logs.
        """

        async def _send(message: dict) -> None:
            if message["type"] == "http.response.start":
                logger.info(
                    "mcp_client_initialize",
                    extra={
                        **client,
                        "authenticated": authenticated,
                        "status": message.get("status"),
                        "user_agent": _clip(hdr.get("user-agent"), 200),
                    },
                )
            await send(message)

        return _send

    @staticmethod
    def _log_auth_challenge(
        method: str,
        body: bytes,
        hdr: Headers,
        init_client: dict[str, str | None] | None,
    ) -> None:
        """Log a 401 on /mcp with the client it belongs to.

        A ``tools/call`` challenge is the stuck-client signal: that client
        listed tools but never signed in.
        """
        client = init_client or _user_agent_client(hdr.get("user-agent"))
        rpc_methods = [
            m["method"][:64]
            for m in _mcp_messages(body)
            if isinstance(m.get("method"), str)
        ][:5]
        logger.info(
            "mcp_auth_challenge",
            extra={
                **client,
                "http_method": method,
                "rpc_methods": rpc_methods,
                "user_agent": _clip(hdr.get("user-agent"), 200),
            },
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET")
        logger.debug(
            "middleware_auth_enter",
            extra={"path": path, "method": method},
        )

        hdr = Headers(scope=scope)
        # The platform proxy's peer (--forwarded-allow-ips), or behind
        # Cloudflare the visitor Cloudflare reports (client_address.py).
        client = scope.get("client")
        caller_ip = visitor_ip(str(client[0]) if client and client[0] else None, hdr)
        api_key: str | None = None
        auth_header = hdr.get("authorization", "")
        bearer_present = False
        bearer_is_jwt = False
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            bearer_present = bool(token)
            if token:
                bearer_is_jwt = looks_like_jwt(token)
                try:
                    # JWT -> validated + decrypted key; raw aw_ key -> passed through
                    api_key = resolve_bearer_token(token)
                except Exception:
                    pass

        xkey_present = bool(hdr.get("x-api-key", "").strip())
        if not api_key:
            api_key = hdr.get("x-api-key", "").strip() or None

        body = b""
        init_client: dict[str, str | None] | None = None
        if path == MCP_PATH and method == "POST":
            body, replay = await _read_body(receive)
            receive = _replaying_receive(replay, receive)
            messages = _mcp_messages(body)
            init_client = _initialize_client(messages)
        if init_client is not None:
            send = self._log_initialize(send, init_client, hdr, authenticated=api_key is not None)
        if path == MCP_PATH:
            known = init_client or _user_agent_client(hdr.get("user-agent"))
            tag_request(
                mcp_client=known.get("client_name"),
                mcp_client_version=known.get("client_version"),
                mcp_authenticated=api_key is not None,
            )
            set_request_limit_wait(_LIMIT_WAIT.get((known.get("client_name") or "").lower(), DEFAULT_LIMIT_WAIT))

        if (
            api_key is None
            and path == MCP_PATH
            and method == "POST"
            and _public_mcp_methods_only(body)
        ):
            logger.debug("middleware_auth_public_mcp", extra={"path": path})
            set_request_api_key(None)
            set_request_client_ip(None)
            try:
                await self.app(scope, receive, send)
            finally:
                set_request_api_key(None)
                set_request_client_ip(None)
            return

        if path not in EXEMPT_PATHS and method != "OPTIONS" and api_key is None:
            if path == MCP_PATH:
                self._log_auth_challenge(method, body, hdr, init_client)
            resp = JSONResponse(
                {
                    "error": "unauthorized",
                    "error_description": (
                        "Authentication required. "
                        "Get a free API key at "
                        "asterwise.com/dashboard "
                        "or connect via OAuth."
                    ),
                },
                status_code=401,
                headers={
                    "WWW-Authenticate": _WWW_AUTHENTICATE_MCP,
                    "Content-Type": "application/json",
                },
            )
            await resp(scope, receive, send)
            return

        set_request_api_key(api_key)
        set_request_client_ip(caller_ip)
        logger.debug(
            "middleware_auth",
            extra={
                "path": path,
                "has_api_key": api_key is not None,
                "method": (
                    ("bearer_jwt" if bearer_is_jwt else "bearer_raw_key")
                    if bearer_present
                    else "x_api_key"
                    if xkey_present
                    else "none"
                ),
            },
        )
        try:
            await self.app(scope, receive, send)
        finally:
            set_request_api_key(None)
            set_request_client_ip(None)


# OAuth sign-in limits (in-memory, per process).
# Hosted clients (Claude.ai, ChatGPT) send every user's sign-in and token
# renewal from a few shared addresses, so a per-address limit alone would make
# all their users share one small budget. Each sign-in is counted on its own
# key (the auth code, refresh token, client id or revoked token, hashed); the
# address keeps only a high overall cap against floods. Registration names no
# user, so it counts toward the address cap only; asterwise-api limits
# registrations per address itself. asterwise-api applies the same two
# numbers to token and revoke requests (app/api/oauth_limits.py).
_oauth_attempts: dict[str, list[float]] = {}
_OAUTH_PER_GRANT_MAX = 10
_OAUTH_PER_ADDRESS_MAX = 300
_OAUTH_WINDOW_SEC = 60.0
_OAUTH_TRACKED_KEYS_MAX = 50_000
_OAUTH_LIMIT_FIELDS = {
    "authorization_code": "code",
    "refresh_token": "refresh_token",
    "client_credentials": "client_id",
}


def _oauth_grant_key(body: Any) -> str | None:
    """A hashed key for the one sign-in a token request is about, if any."""
    if not isinstance(body, dict):
        return None
    grant_type = str(body.get("grant_type") or "")
    field = _OAUTH_LIMIT_FIELDS.get(grant_type)
    value = str(body.get(field) or "").strip() if field else ""
    if not value:
        return None
    digest = hashlib.sha256(f"{grant_type}:{value}".encode()).hexdigest()
    return digest[:32]


def _oauth_revoke_key(body: Any) -> str | None:
    """A hashed key for the token a revoke request names, if any."""
    if not isinstance(body, dict):
        return None
    value = str(body.get("token") or "").strip()
    if not value:
        return None
    return hashlib.sha256(f"revoke:{value}".encode()).hexdigest()[:32]


def _oauth_recent(key: str, now: float) -> list[float]:
    times = _oauth_attempts.setdefault(key, [])
    times[:] = [t for t in times if now - t < _OAUTH_WINDOW_SEC]
    return times


def _oauth_rate_allow(client_ip: str, grant_key: str | None = None) -> bool:
    now = time.time()
    # Drop buckets that have fully aged out so the dict cannot grow without bound.
    if len(_oauth_attempts) > _OAUTH_TRACKED_KEYS_MAX:
        stale = [k for k, ts in _oauth_attempts.items() if not ts or now - ts[-1] >= _OAUTH_WINDOW_SEC]
        for k in stale:
            _oauth_attempts.pop(k, None)
    by_address = _oauth_recent(f"ip:{client_ip}", now)
    by_grant = _oauth_recent(f"grant:{grant_key}", now) if grant_key else None
    if len(by_address) >= _OAUTH_PER_ADDRESS_MAX:
        return False
    if by_grant is not None and len(by_grant) >= _OAUTH_PER_GRANT_MAX:
        return False
    by_address.append(now)
    if by_grant is not None:
        by_grant.append(now)
    return True


def _oauth_too_many() -> JSONResponse:
    return JSONResponse(
        {
            "error": "too_many_requests",
            "error_description": "Too many sign-in requests. Try again in a minute.",
        },
        status_code=429,
        headers={"Retry-After": "60"},
    )


def _api_base() -> str:
    return os.getenv("ASTERWISE_API_BASE_URL", "").rstrip("/")


def _internal_bearer_headers() -> dict[str, str] | None:
    token = os.getenv("INTERNAL_API_TOKEN", "").strip()
    if not token:
        return None
    return {"Authorization": f"Bearer {token}"}


# Cursor's fixed MCP OAuth callback URI uses a custom scheme.
ALLOWED_CUSTOM_SCHEME_URIS = frozenset([
    "cursor://anysphere.cursor-mcp/oauth/callback",
])


def _redirect_uri_allowed(uri: str) -> bool:
    if uri.strip() in ALLOWED_CUSTOM_SCHEME_URIS:
        return True
    p = urlparse(uri.strip())
    if not p.scheme or not p.netloc:
        return False
    if p.scheme == "https":
        return True
    if p.scheme != "http":
        return False
    host = (p.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    return host.endswith(".localhost")


def _response_body_bytes(resp: Response) -> bytes:
    """Read body from Starlette ``Response`` (``body``) or httpx-like (``content``)."""
    raw = getattr(resp, "body", None)
    if raw is None:
        raw = getattr(resp, "content", b"")
    if isinstance(raw, memoryview):
        return raw.tobytes()
    if isinstance(raw, bytes):
        return raw
    return bytes(raw)


async def _forward_upstream_json(
    path: str,
    body: dict,
    *,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    base = _api_base()
    if not base:
        return JSONResponse(
            {
                "error": "server_error",
                "error_description": "ASTERWISE_API_BASE_URL is not configured",
            },
            status_code=500,
        )
    url = f"{base}{path}"
    headers = dict(extra_headers or {})
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(url, json=body, headers=headers)
        ct = r.headers.get("content-type") or "application/json"
        media = ct.split(";")[0].strip()
        return Response(content=r.content, status_code=r.status_code, media_type=media)
    except httpx.RequestError as e:
        logger.warning(
            "upstream_oauth_unreachable",
            extra={"url": url, "error": str(e)},
        )
        return JSONResponse(
            {
                "error": "temporarily_unavailable",
                "error_description": "Upstream OAuth service unreachable",
            },
            status_code=503,
        )


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    _ = server
    client = get_client()
    await client.open()
    try:
        yield {}
    finally:
        await client.close()


SERVER_VERSION = "1.0.1"  # also reported by /health and server.json

mcp = FastMCP(
    "asterwise_mcp",
    version=SERVER_VERSION,
    instructions="""
  Asterwise calculates astrology, panchanga, numerology and tarot from the details the user gives.
  Every tool only reads and calculates; none of them changes any data. Calling a tool needs an
  Asterwise account: sign in when your app asks.

  What the tools cover:
  - Vedic astrology (sidereal): birth charts, divisional charts, yogas, doshas, dashas, transits,
    yearly charts (Varshaphal), KP, Lal Kitab, Prashna, Sade Sati, remedies, gemstones and
    moon-sign horoscopes.
  - Panchanga and timing: daily and monthly panchanga, Rahu Kaal, choghadiya, hora, muhurta search,
    Tamil panchanga and the Hindu festival calendar.
  - Kundli matching for couples: Ashtakoota (Guna Milan), Dashakoot, Porutham, Thirumana Porutham and
    Papa Samyam.
  - Western astrology (tropical): natal charts, aspects, transits, synastry, composite charts,
    returns, progressions, solar arc, horary, eclipses, moon phases and planetary hours.
  - Numerology: Pythagorean and Chaldean numbers, personal cycles, compatibility, name, mobile,
    vehicle and business-name readings, and angel numbers.
  - Tarot (78 cards), crystals and dream symbols.
  - Place lookup: asterwise_geocode turns a place name into latitude, longitude and timezone.

  How to call the tools:
  - Birth data: date YYYY-MM-DD, time HH:MM (24-hour local time), latitude and longitude in decimal
    degrees, and timezone as an IANA name (for example Asia/Kolkata).
  - If the user gives only a city name, call asterwise_geocode first.
  - Unknown birth time: leave time out where it is optional; never pass 00:00, which is read as
    midnight. If a tool requires the time, ask the user instead of guessing.
  - Vedic tools use the Lahiri ayanamsa unless the user asks for KP, Raman or tropical. Western
    tools use the tropical zodiac, with Placidus houses by default.
  - Every tool accepts response_format: markdown (readable, the default) or json (structured).

  Results follow traditional astrology, numerology and tarot texts. Present them as traditional
  guidance for the user to weigh, not as scientific predictions or as medical, legal or financial
  advice.
""",
    lifespan=lifespan,
)

# Tools whose name changed. The old name still answers for 30 days but is not
# listed. Remove an entry after its date.
RENAMED_TOOLS: dict[str, str] = {
    # until 2027-01-19: "special ascendants" did not describe what the tool returns
    "asterwise_get_special_ascendants": "asterwise_get_atmakaraka_ishta_devata",
}


class _RenamedToolMiddleware(Middleware):
    async def on_call_tool(self, context, call_next):
        new_name = RENAMED_TOOLS.get(context.message.name)
        if new_name:
            context = context.copy(message=context.message.model_copy(update={"name": new_name}))
        return await call_next(context)


mcp.add_middleware(_RenamedToolMiddleware())
mcp.add_middleware(CompactToolList())
mcp.add_middleware(ReadableInputErrors())
mcp.add_middleware(TidyInputs())


def _register_tools() -> None:
    natal.register(mcp)
    varshaphal.register(mcp)
    dasha.register(mcp)
    matchmaking.register(mcp)
    panchanga.register(mcp)
    panchanga_ext.register(mcp)
    vedic_reference.register(mcp)
    yoga_dosha.register(mcp)
    numerology.register(mcp)
    numerology_gaps.register(mcp)
    angel_numbers.register(mcp)
    crystals.register(mcp)
    dreams.register(mcp)
    horoscope.register(mcp)
    western.register(mcp)
    factors.register(mcp)
    tarot.register(mcp)


_register_tools()

from param_docs import describe_parameters  # noqa: E402

_undescribed_params = describe_parameters(mcp)
if _undescribed_params:
    logger.warning(
        "tool_parameters_undescribed",
        extra={"params": _undescribed_params[:20], "count": len(_undescribed_params)},
    )


_UPSTREAM_PROBE_TIMEOUT = httpx.Timeout(3.0)


def _describe_exception(exc: BaseException) -> str:
    """Exception type plus message; httpx timeouts stringify to '' so the type matters."""
    name = type(exc).__name__
    msg = str(exc).strip()
    return f"{name}: {msg}" if msg else name


async def _probe_upstream(base: str) -> tuple[bool, str | None]:
    """GET {base}/health once. Reuses the pooled client when the app lifespan opened it."""
    pooled = get_client()._http  # None before lifespan (e.g. ASGI test transports)
    try:
        if pooled is not None:
            r = await pooled.get("/health", timeout=_UPSTREAM_PROBE_TIMEOUT)
        else:
            async with httpx.AsyncClient(timeout=_UPSTREAM_PROBE_TIMEOUT) as c:
                r = await c.get(f"{base}/health")
        if r.status_code == 200:
            return True, None
        return False, f"upstream /health returned HTTP {r.status_code}"
    except Exception as e:  # noqa: BLE001 - report, never raise from a health probe
        return False, _describe_exception(e)


async def health_check(request: Request) -> Response:
    """
    Liveness for the platform health check, plus upstream reachability as data.

    Always 200 while this process can serve requests. Railway polls this path
    (railway.toml healthcheckPath); returning 503 on an upstream blip made the
    platform restart or fail deploys of this service for a fault it does not own.
    Monitor ``upstream.reachable`` / ``status == "degraded"`` for the API itself.
    """
    _ = request
    start = time.perf_counter()
    base = os.getenv("ASTERWISE_API_BASE_URL", "").rstrip("/")

    if base:
        upstream_ok, upstream_error = await _probe_upstream(base)
    else:
        upstream_ok, upstream_error = False, "ASTERWISE_API_BASE_URL not set"

    elapsed = round((time.perf_counter() - start) * 1000, 1)
    body = {
        "status": "ok" if upstream_ok else "degraded",
        "liveness": "ok",
        "version": SERVER_VERSION,
        "upstream": {"reachable": upstream_ok, "error": upstream_error},
        "latency_ms": elapsed,
    }
    return JSONResponse(body, status_code=200)


async def oauth_metadata(request: Request) -> Response:
    """OAuth 2.0 Authorization Server Metadata (RFC 8414)."""
    _ = request
    return JSONResponse(
        {
            "issuer": "https://mcp.asterwise.com",
            "authorization_endpoint": "https://mcp.asterwise.com/authorize",
            "token_endpoint": "https://mcp.asterwise.com/oauth/token",
            "registration_endpoint": "https://mcp.asterwise.com/oauth/register",
            "token_endpoint_auth_methods_supported": [
                "client_secret_post",
                "none",
            ],
            # Client ID Metadata Documents (MCP authorization spec):
            # clients may use an HTTPS URL as client_id; asterwise-api
            # fetches and validates the document.
            "client_id_metadata_document_supported": True,
            "grant_types_supported": [
                "authorization_code",
                "client_credentials",
                "refresh_token",
            ],
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": [
                "asterwise:read",
            ],
            "revocation_endpoint": "https://mcp.asterwise.com/oauth/revoke",
        }
    )


async def openid_metadata(request: Request) -> Response:
    """OpenID Connect Discovery (for broad compatibility)."""
    _ = request
    return JSONResponse(
        {
            "issuer": "https://mcp.asterwise.com",
            "authorization_endpoint": "https://mcp.asterwise.com/authorize",
            "token_endpoint": "https://mcp.asterwise.com/oauth/token",
            "registration_endpoint": "https://mcp.asterwise.com/oauth/register",
            "token_endpoint_auth_methods_supported": [
                "client_secret_post",
                "none",
            ],
            # Client ID Metadata Documents (MCP authorization spec):
            # clients may use an HTTPS URL as client_id; asterwise-api
            # fetches and validates the document.
            "client_id_metadata_document_supported": True,
            "grant_types_supported": [
                "authorization_code",
                "client_credentials",
                "refresh_token",
            ],
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": [
                "asterwise:read",
            ],
            "revocation_endpoint": "https://mcp.asterwise.com/oauth/revoke",
        }
    )


async def oauth_protected_resource_metadata(request: Request) -> Response:
    """OAuth 2.0 Protected Resource Metadata (MCP authorization, 2025-06-18)."""
    _ = request
    return JSONResponse(
        {
            "resource": "https://mcp.asterwise.com/mcp",
            "authorization_servers": ["https://mcp.asterwise.com"],
            "scopes_supported": ["asterwise:read"],
            "bearer_methods_supported": ["header"],
        }
    )


async def glama_metadata(request: Request) -> Response:
    """Glama MCP server claim verification (https://glama.ai)."""
    _ = request
    return JSONResponse(
        {
            "$schema": "https://glama.ai/mcp/schemas/connector.json",
            "maintainers": [
                {"email": "asterwiselabs@gmail.com"},
            ],
        }
    )


_SERVER_CARD_CACHE: dict[str, object] | None = None


async def server_card(request: Request) -> Response:
    """Static MCP server card (https://smithery.ai/docs/build/publish).

    Directories whose scanners cannot pass our auth wall (Smithery uses
    Client ID Metadata Documents, not dynamic registration) read tool
    metadata from here instead of tools/list. Built once from the same
    registry that serves tools/list, so the two never drift.
    """
    _ = request
    global _SERVER_CARD_CACHE
    if _SERVER_CARD_CACHE is None:
        tools = [
            t.to_mcp_tool().model_dump(mode="json", exclude_none=True)
            for t in await mcp.list_tools()
        ]
        prompts = [
            p.to_mcp_prompt().model_dump(mode="json", exclude_none=True)
            for p in await mcp.list_prompts()
        ]
        _SERVER_CARD_CACHE = {
            "serverInfo": {"name": mcp.name, "version": SERVER_VERSION},
            "authentication": {
                "required": True,
                "schemes": ["oauth2", "apiKey"],
                "apiKey": {"in": "header", "name": "x-api-key"},
                "documentation": "https://asterwise.com/mcp",
            },
            "tools": tools,
            "resources": [],
            "prompts": prompts,
        }
    return JSONResponse(
        _SERVER_CARD_CACHE,
        headers={"Cache-Control": "public, max-age=3600"},
    )


async def openai_apps_challenge(request: Request) -> Response:
    """OpenAI Apps domain verification challenge (plain text token)."""
    _ = request
    token = os.getenv("OPENAI_APPS_CHALLENGE_TOKEN", "").strip()
    if not token:
        return Response(status_code=404)
    return Response(
        content=token,
        status_code=200,
        media_type="text/plain",
    )


async def oauth_dynamic_client_register(request: Request) -> Response:
    """RFC 7591-style dynamic client registration (proxied to asterwise-api)."""
    client_ip = visitor_ip(request.client.host if request.client else None, request.headers) or "unknown"
    if not _oauth_rate_allow(client_ip):
        return _oauth_too_many()

    try:
        body = await _parse_request_body(request)

        if body is _JSON_BODY_PARSE_FAILED:
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "Request body must be valid JSON",
                },
                status_code=400,
            )

        if not isinstance(body, dict):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "Request body must be a JSON object",
                },
                status_code=400,
            )

        redirect_uris = body.get("redirect_uris")
        if not isinstance(redirect_uris, list) or len(redirect_uris) == 0:
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "redirect_uris must be a non-empty array",
                },
                status_code=400,
            )
        if not all(isinstance(u, str) and u.strip() for u in redirect_uris):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "Each redirect_uris entry must be a non-empty string",
                },
                status_code=400,
            )
        for u in redirect_uris:
            if not _redirect_uri_allowed(u):
                return JSONResponse(
                    {
                        "error": "invalid_request",
                        "error_description": (
                            "All redirect_uris must use https, or http only for "
                            "localhost development"
                        ),
                    },
                    status_code=400,
                )

        grant_types = body.get("grant_types")
        if grant_types is None:
            grant_types = ["authorization_code"]
        elif not isinstance(grant_types, list) or not all(
            isinstance(g, str) for g in grant_types
        ):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "grant_types must be a list of strings",
                },
                status_code=400,
            )

        scope = body.get("scope")
        if scope is None:
            scope = "asterwise:read"
        elif not isinstance(scope, str):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "scope must be a string",
                },
                status_code=400,
            )

        client_name = body.get("client_name")
        if client_name is not None and not isinstance(client_name, str):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "client_name must be a string",
                },
                status_code=400,
            )

        hdrs = _internal_bearer_headers()
        if hdrs is None:
            return JSONResponse(
                {
                    "error": "service_unavailable",
                    "error_description": "Client registration is not configured",
                },
                status_code=503,
            )

        upstream_body = {
            "client_name": client_name,
            "redirect_uris": redirect_uris,
            "grant_types": grant_types,
            "scope": scope,
        }
        resp = await _forward_upstream_json(
            "/v1/oauth/register",
            upstream_body,
            extra_headers={**hdrs, **forwarded_client_ip_headers(client_ip)},
        )
        if resp.status_code == 503:
            return resp
        if resp.status_code >= 500:
            return JSONResponse(
                {
                    "error": "server_error",
                    "error_description": "Registration failed",
                },
                status_code=500,
            )
        if resp.status_code not in (200, 201):
            raw = _response_body_bytes(resp)
            try:
                err_body = json.loads(raw.decode("utf-8"))
            except Exception:
                err_body = {
                    "error": "invalid_request",
                    "error_description": raw.decode("utf-8", errors="replace"),
                }
            return JSONResponse(err_body, status_code=resp.status_code)

        try:
            data = json.loads(_response_body_bytes(resp).decode("utf-8"))
        except Exception:
            logger.exception("register_upstream_bad_json")
            return JSONResponse(
                {
                    "error": "server_error",
                    "error_description": "Invalid upstream response",
                },
                status_code=500,
            )

        if "client_id" not in data or "client_secret" not in data:
            return JSONResponse(
                {
                    "error": "server_error",
                    "error_description": "Invalid upstream registration response",
                },
                status_code=500,
            )

        cid = data["client_id"]
        csec = data["client_secret"]
        issued = int(time.time())
        return JSONResponse(
            {
                "client_id": cid,
                "client_secret": csec,
                "client_id_issued_at": issued,
                "client_secret_expires_at": 0,
                "redirect_uris": redirect_uris,
                "grant_types": grant_types,
                "scope": scope,
                "token_endpoint_auth_method": "client_secret_post",
            },
            status_code=201,
        )
    except Exception:
        logger.exception("register_unhandled")
        return JSONResponse(
            {
                "error": "server_error",
                "error_description": "Registration failed",
            },
            status_code=500,
        )


async def oauth_revoke(request: Request) -> Response:
    """RFC 7009 token revocation, proxied to asterwise-api.

    200 once the API has handled it (it answers 200 whether or not the token
    existed). When the API can't be reached or refuses for now (rate limit,
    server error), 503 with Retry-After, as RFC 7009 section 2.2.1 provides:
    the client must then treat the token as still valid and may try again.
    Until 2026-12 this always answered 200 and sent no caller address, so a
    refused revoke left the connection live and nobody knew.
    """
    client_ip = visitor_ip(request.client.host if request.client else None, request.headers) or "unknown"
    body: dict[str, Any] = {}
    try:
        raw = await request.json()
        if isinstance(raw, dict):
            body = raw
    except Exception:
        try:
            form = await request.form()
            body = {str(k): v for k, v in form.multi_items()}
        except Exception:
            body = {}

    if not _oauth_rate_allow(client_ip, _oauth_revoke_key(body)):
        return _revoke_unavailable(None)

    base = _api_base()
    if not base:
        logger.warning("oauth_revoke_no_upstream")
        return _revoke_unavailable(None)
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base}/v1/oauth/revoke",
                json=body,
                headers=forwarded_client_ip_headers(client_ip),
            )
    except httpx.RequestError as exc:
        logger.warning("oauth_revoke_upstream_unreachable", extra={"error_type": type(exc).__name__})
        return _revoke_unavailable(None)
    if resp.status_code == 200:
        return Response(status_code=200)
    if resp.status_code == 429 or resp.status_code >= 500:
        logger.warning("oauth_revoke_upstream_refused", extra={"upstream_status": resp.status_code})
        return _revoke_unavailable(resp.headers.get("retry-after"))
    # Any other answer is the API's verdict on the request: pass it on.
    logger.warning("oauth_revoke_upstream_rejected", extra={"upstream_status": resp.status_code})
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/json"),
    )


def _revoke_unavailable(retry_after: str | None) -> JSONResponse:
    wait = retry_after if retry_after and retry_after.isdigit() else "60"
    return JSONResponse(
        {
            "error": "temporarily_unavailable",
            "error_description": "Could not revoke the token right now. Try again shortly.",
        },
        status_code=503,
        headers={"Retry-After": wait},
    )


async def oauth_token(request: Request) -> Response:
    """OAuth token: client_credentials (local JWT) or proxy auth_code / refresh to API."""
    client_ip = visitor_ip(request.client.host if request.client else None, request.headers) or "unknown"
    try:
        body = await _parse_request_body(request)

        if not _oauth_rate_allow(client_ip, _oauth_grant_key(body)):
            return _oauth_too_many()

        if body is _JSON_BODY_PARSE_FAILED:
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "Request body must be valid JSON",
                },
                status_code=400,
            )

        if not isinstance(body, dict):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "error_description": "Request body must be a JSON object",
                },
                status_code=400,
            )

        grant_type = body.get("grant_type", "")

        if grant_type == "authorization_code":
            # client_secret is optional: public clients (Client ID Metadata
            # Documents) authenticate with PKCE only. asterwise-api enforces
            # which clients may omit it.
            required = (
                "code",
                "redirect_uri",
                "client_id",
                "code_verifier",
            )
            for k in required:
                v = body.get(k)
                if v is None or (isinstance(v, str) and not str(v).strip()):
                    return JSONResponse(
                        {
                            "error": "invalid_request",
                            "error_description": (
                                f"Missing or empty required field: {k}"
                            ),
                        },
                        status_code=400,
                    )
            return await _forward_upstream_json(
                "/v1/oauth/token", dict(body),
                extra_headers=forwarded_client_ip_headers(client_ip),
            )

        if grant_type == "refresh_token":
            for k in ("refresh_token", "client_id"):
                v = body.get(k)
                if v is None or (isinstance(v, str) and not str(v).strip()):
                    return JSONResponse(
                        {
                            "error": "invalid_request",
                            "error_description": (
                                f"Missing or empty required field: {k}"
                            ),
                        },
                        status_code=400,
                    )
            return await _forward_upstream_json(
                "/v1/oauth/token", dict(body),
                extra_headers=forwarded_client_ip_headers(client_ip),
            )

        if grant_type != "client_credentials":
            return JSONResponse(
                {
                    "error": "unsupported_grant_type",
                    "error_description": f"Unsupported grant_type: {grant_type!r}",
                },
                status_code=400,
            )

        client_id = str(body.get("client_id", "")).strip()
        client_secret = str(body.get("client_secret", "")).strip()

        if not client_id or not client_secret:
            return JSONResponse(
                {
                    "error": "invalid_client",
                    "error_description": (
                        "Both client_id and client_secret are required. "
                        "They must equal your Asterwise API key."
                    ),
                },
                status_code=401,
            )

        try:
            cid_b = client_id.encode("utf-8")
            csec_b = client_secret.encode("utf-8")
            if len(cid_b) != len(csec_b) or not hmac.compare_digest(cid_b, csec_b):
                return JSONResponse(
                    {
                        "error": "invalid_client",
                        "error_description": (
                            "client_id and client_secret must match and must equal "
                            "your Asterwise API key."
                        ),
                    },
                    status_code=401,
                )
        except Exception:
            return JSONResponse(
                {"error": "invalid_client", "error_description": "Invalid credentials."},
                status_code=401,
            )

        try:
            # The key's own record: the one account endpoint an API key may
            # call (account management needs a dashboard sign-in).
            await get_client().get(
                "/v1/keys/me",
                client_id,
                timeout=10.0,
            )
        except AsterwiseAPIError as e:
            return JSONResponse(
                {"error": "invalid_client", "error_description": str(e)},
                status_code=401,
            )
        except httpx.TimeoutException:
            return JSONResponse(
                {
                    "error": "temporarily_unavailable",
                    "error_description": (
                        "Upstream validation timed out. Try again in a moment. "
                        "Check status.asterwise.com"
                    ),
                },
                status_code=503,
            )
        except Exception as e:
            logger.error(
                "oauth_upstream_error",
                extra={"error": str(e), "error_type": type(e).__name__},
            )
            return JSONResponse(
                {
                    "error": "server_error",
                    "error_description": (
                        "Token issuance failed. Check status.asterwise.com"
                    ),
                },
                status_code=500,
            )

        try:
            token = create_token(client_id)
        except RuntimeError as e:
            return JSONResponse(
                {"error": "server_error", "error_description": str(e)},
                status_code=503,
            )

        return JSONResponse(
            {
                "access_token": token,
                "token_type": "bearer",
                "expires_in": TOKEN_TTL,
                "scope": "asterwise:read",
            }
        )
    except Exception:
        logger.exception("oauth_token_unhandled")
        return JSONResponse(
            {
                "error": "server_error",
                "error_description": "Token endpoint failed. Check status.asterwise.com",
            },
            status_code=500,
        )


async def oauth_authorize_proxy(request: Request) -> Response:
    """
    Proxy OAuth authorization to asterwise.com consent page.
    Claude.ai requires authorization_endpoint on same domain
    as the MCP server.
    """
    query_string = str(request.url.query)
    frontend_url = os.getenv(
        "FRONTEND_URL", "https://asterwise.com"
    ).rstrip("/")
    redirect_url = (
        f"{frontend_url}/oauth/authorize"
        f"?{query_string}" if query_string
        else f"{frontend_url}/oauth/authorize"
    )
    return Response(
        status_code=302,
        headers={"Location": redirect_url}
    )


async def head_handler(request: Request) -> Response:
    _ = request
    return Response(
        status_code=200,
        headers={
            "MCP-Protocol-Version": "2025-06-18",
        }
    )


async def root_redirect(request: Request) -> Response:
    """GET / has no MCP meaning; send humans (and crawlers) to the product page."""
    _ = request
    return RedirectResponse("https://asterwise.com/mcp/", status_code=301)


_ROBOTS_TXT = "User-agent: *\nDisallow: /\n"


async def robots_txt(request: Request) -> Response:
    """
    This host serves the MCP protocol and OAuth endpoints only; there is nothing
    to index. Without this route the auth middleware answered robots.txt with
    401, which Google treats as "no rules" and then crawls every path into 401s.
    """
    _ = request
    return PlainTextResponse(_ROBOTS_TXT, headers={"Cache-Control": "public, max-age=86400"})


# Public ASGI app — explicit custom Router first; everything else to FastMCP (no greedy Mount("/")).
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Route, Router

# FastMCP ASGI app — MCP protocol + lifespan (session manager, httpx client).
# Stateless: every request stands on its own, so a chat keeps working after a
# long pause or a deploy. No tool keeps anything between requests.
_mcp_asgi = mcp.http_app(transport="streamable-http", stateless_http=True)

_custom_route_keys = frozenset(
    {
        ("/", "HEAD"),
        ("/", "GET"),
        ("/robots.txt", "GET"),
        ("/robots.txt", "HEAD"),
        ("/health", "GET"),
        ("/health", "HEAD"),
        ("/.well-known/oauth-authorization-server", "GET"),
        ("/.well-known/oauth-authorization-server/mcp", "GET"),
        ("/.well-known/openid-configuration", "GET"),
        ("/.well-known/oauth-protected-resource", "GET"),
        ("/.well-known/oauth-protected-resource/mcp", "GET"),
        ("/.well-known/glama.json", "GET"),
        ("/.well-known/mcp/server-card.json", "GET"),
        ("/.well-known/openai-apps-challenge", "GET"),
        ("/authorize", "GET"),
        ("/token", "POST"),
        ("/register", "POST"),
        ("/oauth/authorize", "GET"),
        ("/oauth/register", "POST"),
        ("/oauth/token", "POST"),
        ("/oauth/revoke", "POST"),
    }
)
_custom_paths = frozenset(p for p, _ in _custom_route_keys)

_custom_routes = [
    Route(
        "/",
        endpoint=head_handler,
        methods=["HEAD"],
    ),
    Route(
        "/",
        endpoint=root_redirect,
        methods=["GET"],
    ),
    Route(
        "/robots.txt",
        endpoint=robots_txt,
        methods=["GET", "HEAD"],
    ),
    Route(
        "/health",
        endpoint=health_check,
        methods=["GET", "HEAD"],
    ),
    Route(
        "/.well-known/oauth-authorization-server",
        endpoint=oauth_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/oauth-authorization-server/mcp",
        endpoint=oauth_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/openid-configuration",
        endpoint=openid_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/oauth-protected-resource",
        endpoint=oauth_protected_resource_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/oauth-protected-resource/mcp",
        endpoint=oauth_protected_resource_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/glama.json",
        endpoint=glama_metadata,
        methods=["GET"],
    ),
    Route(
        "/.well-known/mcp/server-card.json",
        endpoint=server_card,
        methods=["GET"],
    ),
    Route(
        "/.well-known/openai-apps-challenge",
        endpoint=openai_apps_challenge,
        methods=["GET"],
    ),
    Route(
        "/authorize",
        endpoint=oauth_authorize_proxy,
        methods=["GET"],
    ),
    Route(
        "/token",
        endpoint=oauth_token,
        methods=["POST"],
    ),
    Route(
        "/register",
        endpoint=oauth_dynamic_client_register,
        methods=["POST"],
    ),
    Route(
        "/oauth/authorize",
        endpoint=oauth_authorize_proxy,
        methods=["GET"],
    ),
    Route(
        "/oauth/register",
        endpoint=oauth_dynamic_client_register,
        methods=["POST"],
    ),
    Route(
        "/oauth/token",
        endpoint=oauth_token,
        methods=["POST"],
    ),
    Route(
        "/oauth/revoke",
        endpoint=oauth_revoke,
        methods=["POST"],
    ),
]

_custom_router = Router(routes=_custom_routes)


async def _dispatch_app(scope: Scope, receive: Receive, send: Send) -> None:
    """Lifespan → FastMCP; HTTP → custom routes when path+method match, else FastMCP."""
    if scope["type"] == "lifespan":
        await _mcp_asgi(scope, receive, send)
        return
    if scope["type"] == "websocket":
        await _mcp_asgi(scope, receive, send)
        return
    if scope["type"] != "http":
        await _mcp_asgi(scope, receive, send)
        return

    path = scope.get("path", "")
    method = scope.get("method", "GET")
    if (path, method) in _custom_route_keys or (
        method == "OPTIONS" and path in _custom_paths
    ):
        await _custom_router(scope, receive, send)
        return
    await _mcp_asgi(scope, receive, send)


# CORS outermost, then security headers, then the body limit (before anything
# reads a body), then API key auth, then dispatch.
app = wrap_asgi(CORSMiddleware(
    SecurityHeadersASGIWrapper(BodyLimitASGIWrapper(APIKeyASGIWrapper(_dispatch_app))),
    allow_origins=["*"],
    allow_methods=["GET", "HEAD", "POST", "OPTIONS", "DELETE"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-API-Key",
        "Accept",
        "Mcp-Session-Id",
    ],
    expose_headers=["Mcp-Session-Id", "WWW-Authenticate"],
    allow_credentials=False,
))


if __name__ == "__main__":
    host = os.getenv("MCP_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_SERVER_PORT", "8000"))
    mcp.run(
        transport="streamable-http",
        stateless_http=True,
        host=host,
        port=port,
    )
