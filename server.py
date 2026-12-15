"""Asterwise MCP server — streamable HTTP, OAuth, health, structured logs."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from urllib.parse import urlparse
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from auth import forwarded_client_ip_headers
from client_address import caller_ip as visitor_ip
from context import set_request_api_key, set_request_client_ip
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
OAUTH_ON_INITIALIZE_CLIENTS = frozenset({"cursor", "cursor-vscode"})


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


# Which client opened each MCP session, so a later 401 on that session (a
# tools/call from a client that connected anonymously and never signed in)
# can be attributed. In-memory and bounded: attribution is best effort.
_MCP_SESSION_CLIENTS: OrderedDict[str, dict[str, str | None]] = OrderedDict()
_MCP_SESSION_CLIENTS_MAX = 10_000


def _remember_session_client(session_id: str, client: dict[str, str | None]) -> None:
    _MCP_SESSION_CLIENTS[session_id] = client
    _MCP_SESSION_CLIENTS.move_to_end(session_id)
    while len(_MCP_SESSION_CLIENTS) > _MCP_SESSION_CLIENTS_MAX:
        _MCP_SESSION_CLIENTS.popitem(last=False)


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
                resp_hdr = Headers(raw=message.get("headers", []))
                session_id = resp_hdr.get("mcp-session-id")
                if session_id:
                    _remember_session_client(session_id, client)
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

        A ``tools/call`` challenge on a session that connected anonymously is
        the stuck-client signal: that client listed tools but never signed in.
        """
        session_id = hdr.get("mcp-session-id")
        client = init_client or (_MCP_SESSION_CLIENTS.get(session_id) if session_id else None)
        rpc_methods = [
            m["method"][:64]
            for m in _mcp_messages(body)
            if isinstance(m.get("method"), str)
        ][:5]
        logger.info(
            "mcp_auth_challenge",
            extra={
                **(client or {"client_name": None, "client_version": None, "protocol_version": None}),
                "http_method": method,
                "rpc_methods": rpc_methods,
                "has_session": bool(session_id),
                "session_client_known": client is not None,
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
            session_id = hdr.get("mcp-session-id")
            known = init_client or (_MCP_SESSION_CLIENTS.get(session_id) if session_id else None) or {}
            tag_request(
                mcp_client=known.get("client_name"),
                mcp_client_version=known.get("client_version"),
                mcp_authenticated=api_key is not None,
            )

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
  You are connected to the Asterwise Astrology and Divination API.

  This server exposes 120 tools. Calling a tool needs an Asterwise account:
  sign in when your app asks, or use an API key from asterwise.com.

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  DOMAIN 1 — VEDIC ASTROLOGY (sidereal)
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_natal_chart — full sidereal natal chart (planets, houses, drishti, arudhas, bhava cusps)
  asterwise_get_divisional_chart — one or all 16 divisional charts (D1–D60) with dignity, vargottama and houses from each varga lagna
  asterwise_get_chart_strength — Shadbala, Bhavbala, Vimshopaka scores
  asterwise_get_yogas — classical yoga detection (raja, dhana, mahapurusha, etc.)
  asterwise_get_doshas — 12 dosha analysis
  asterwise_get_dasha — 5-level Vimshottari Dasha tree
  asterwise_get_ashtottari_dasha — Ashtottari 108-year dasha
  asterwise_get_yogini_dasha — 8-Yogini 36-year dasha
  asterwise_get_char_dasha — Char Dasha
  asterwise_get_dasha_transits — dasha-lord transit correlation
  asterwise_get_gochar — 9-planet Gochar with AVK scores and vedha
  asterwise_get_transits — ingress and station event tables
  asterwise_get_tarabala — Tarabala and Chandrabala over 1-31 days with Moon change times
  asterwise_get_vedic_daily_factors — every Vedic factor for a person on a day, rules named, no weighting
  asterwise_get_vedic_events — timeline of ingresses, stations, Moon, natal conjunctions, eclipses, dasha changes
  asterwise_get_vedic_significations — BPHS house and planet significations with stable ids
  asterwise_get_reference_charts — published test charts with independent reference values
  asterwise_get_ashtakavarga — bindu matrices, trikona/ekadhipatya reductions
  asterwise_get_varshaphal — Tajika annual solar return
  asterwise_get_varshaphal_saham — 10 Tajika Saham sensitive points (Arabic Parts equivalent) for a solar return: Punya/Fortune, Vidya/Education, Yashas/Fame, Mitra/Friends, Mahatmya/Status, Asha/Desires, Karmakarya/Career, Vyapara/Business, Vivaha/Marriage, Santapa/Sorrow
  asterwise_get_varshaphal_harsha_bala — Harsha Bala positional happiness score (0–20) for all 7 classical planets in the Varsha chart: 4 components × 5 points (Sthana, Swakshetra/Uccha, Pum-Stri, Dina-Ratri)
  asterwise_get_special_ascendants — Atmakaraka + Ishta Devata
  asterwise_get_nakshatra_details — 27-nakshatra encyclopaedia
  asterwise_get_gemstone_recommendations — classical Ratna prescriptions
  asterwise_get_remedies — mantra, gem, and charity remedies
  asterwise_get_panchanga — the panchanga day: every tithi, nakshatra, yoga, karana with start/end, sunrise, moonrise, masa, samvat and all timings (Rahu Kaal, Abhijit, Brahma Muhurta, Varjyam, Bhadra ...)
  asterwise_get_panchanga_calendar — monthly Panchanga calendar with kshaya/vriddhi tithis, masa and Bhadra
  asterwise_get_muhurta — auspicious windows for 11 activities (exact ISO times, seasonal bans, optional Tarabala/Chandrabala)
  asterwise_get_choghadiya — 16-segment day Choghadiya
  asterwise_get_hora — 24-planetary Hora table
  asterwise_get_rahu_kaal — Rahu Kaal, Gulika Kaal, Yamaganda
  asterwise_get_tamil_panchanga — Tamil panchanga: Rahu Kalam, Yamagandam, Kuligai, Nalla Neram, Tamil solar month
  asterwise_get_festival_calendar — Hindu festivals, vrats (Ekadashi, Pradosh, Sankashti ...), sankrantis, eclipses and periods (Adhik Maas, Pitru Paksha, Chaturmas) for a year
  asterwise_geocode — place name to latitude, longitude and timezone for any tool
  asterwise_get_kp_chart — KP natal chart with sub-lords
  asterwise_get_kp_significators — KP house significator chains
  asterwise_get_kp_ruling_planets — KP ruling planets now or at a given local date and time
  asterwise_get_lal_kitab_chart — Lal Kitab chart and Rin analysis
  asterwise_get_lal_kitab_remedies — Lal Kitab totkas
  asterwise_get_lal_kitab_annual_chart — Lal Kitab annual chart (varshphal) for a year of life
  asterwise_get_prashna_chart — Prashna (horary) chart
  asterwise_check_sade_sati — Saturn Sade Sati phases and intensity
  asterwise_get_compatibility — Ashtakoota Guna Milan matchmaking
  asterwise_get_dashakoot — 10-koota Dashakoot scoring
  asterwise_get_porutham — Tamil 10-porutham with Rajju/Vedha vetoes
  asterwise_get_thirumana_porutham — Tamil 12-porutham
  asterwise_get_papasamyam — Papasamyam malefic balance
  asterwise_get_horoscope — AI moon-sign horoscope (daily/weekly/monthly/yearly)

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  DOMAIN 2 — WESTERN ASTROLOGY (tropical)
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_western_natal — tropical natal chart (10 planets, dignities incl. Lilly essential-dignity scores, aspects, elements)
  asterwise_get_western_aspects — aspect grid from raw longitudes
  asterwise_get_western_moon_phase — lunar phase for any date
  asterwise_get_western_moon_calendar — monthly lunar phase calendar
  asterwise_get_western_transits_daily — daily transits vs natal
  asterwise_get_western_transits_weekly — 7-day transit window
  asterwise_get_western_transits_monthly — 30-day transit window
  asterwise_get_western_synastry — inter-chart aspect grid (two people)
  asterwise_get_western_composite — midpoint composite chart (method)
  asterwise_get_western_compatibility — compatibility score 0-100
  asterwise_get_western_zodiac_compatibility — sign-to-sign affinity (no birth data needed)
  asterwise_get_western_solar_return — solar return chart for a given year
  asterwise_get_western_lunar_return — next lunar return chart
  asterwise_get_western_planetary_return — next return chart for any planet
  asterwise_get_western_secondary_progressions — day-for-a-year progressed chart
  asterwise_get_western_solar_arc — Solar Arc Directions
  asterwise_get_western_void_of_course_moon — void-of-course Moon periods (traditional rule)
  asterwise_get_western_planetary_hours — 24 planetary hours for a date and place
  asterwise_get_western_profections — annual profections: house, sign, lord of the year
  asterwise_get_western_eclipses — solar and lunar eclipses with natal contacts
  asterwise_get_western_day — one calendar day: planetary hours, void-of-course Moon, Moon sign changes, phase
  asterwise_get_western_daily_factors — every Western factor for a person on a day, Lilly's rules named, no weighting
  asterwise_get_western_events — timeline of exact aspects, ingresses, stations, Moon, eclipses over 1-31 days
  asterwise_get_western_horary — horary chart facts for a question moment (Lilly)
  asterwise_get_western_significations — Lilly's house and planet significations with stable ids

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  DOMAIN 3 — NUMEROLOGY
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_numerology_profile — full Pythagorean profile (LP, Expression, Soul Urge, etc.)
  asterwise_get_expression_number — Expression number from name
  asterwise_get_soul_urge_number — Soul Urge from vowels
  asterwise_get_personality_number — Personality from consonants
  asterwise_get_maturity_number — Maturity (LP + Expression)
  asterwise_get_balance_number — Balance from initials
  asterwise_get_karmic_lessons — missing digit analysis
  asterwise_get_personal_cycles — Personal Year, Month, Day
  asterwise_get_personal_year — Personal Year theme
  asterwise_get_numerology_compatibility — two-person Life Path comparison
  asterwise_get_chaldean_numerology — Chaldean letter-value system
  asterwise_get_lo_shu_grid — Lo Shu magic square from birth digits
  asterwise_get_name_correction — spelling harmony scoring
  asterwise_get_lucky_numbers — numerology lucky number set
  asterwise_get_number_meaning — dictionary entry for 1-9 and master numbers 11, 22, 33
  asterwise_check_mobile_number — phone number harmony analysis
  asterwise_check_vehicle_number — vehicle plate digit analysis
  asterwise_get_business_name_analysis — business name Expression scoring
  asterwise_get_angel_number_today — today's collective angel number (UTC, a given timezone, or a given date)
  asterwise_get_angel_number — lookup a specific angel number sequence (111, 444, 999, 1111, etc.)
  asterwise_get_angel_number_personal — personal angel number from birth date Life Path

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  CRYSTALS
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_crystals — complete crystal database: 54 crystals with Vedic and Western planetary assignments
  asterwise_get_crystal — single crystal lookup by slug or name
  asterwise_get_crystal_by_planet — crystals filtered by Vedic planet (Navaratna first)
  asterwise_get_crystal_recommendations — crystal recommendations by zodiac sign, chakra, or intention
  asterwise_get_crystal_recommendations_natal — natal chart crystal recommendations from house lordship rules on a computed Vedic natal chart; Lagna lord (Life Stone), 9th lord (Fortune Stone), 5th lord (Lucky Stone), Yogakaraka (supreme benefic); only navaratna and uparatna crystals returned; dangerous combinations flagged in warnings[]

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  DREAMS
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_dream_symbols — search and list dream symbols: Western dream-book, Jungian and Indian dream-text readings
  asterwise_get_dream_symbol — one dream symbol by slug, name or alias, with its situations and traditions_agree
  asterwise_interpret_dream — finds the symbols a dream text names (English, word matching, no generated reading)

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  DOMAIN 4 — TAROT (Rider-Waite-Smith, 78 cards)
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  asterwise_get_tarot_cards — complete 78-card catalogue
  asterwise_get_tarot_card — single card by slug ID
  asterwise_get_tarot_major_arcana — 22 Major Arcana
  asterwise_get_tarot_suit — 14 cards by suit (wands/cups/swords/pentacles)
  asterwise_get_tarot_card_of_the_day — deterministic daily card (SHA-256 seeded)
  asterwise_draw_tarot_cards — random draw of N cards (cryptographic randomness)
  asterwise_get_tarot_three_card_spread — Past/Present/Future spread
  asterwise_get_tarot_celtic_cross — 10-card Celtic Cross spread
  asterwise_get_tarot_yes_no — single-card yes/no answer with confidence

  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  RULES
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  Vedic tools: always use lahiri ayanamsa unless user specifies kp, raman, or tropical.
  Western tools: always tropical zodiac. house_system defaults to placidus.
  Matchmaking: check Rajju and Vedha vetoes first. A failed veto overrides Guna score regardless of total.
  Birth data format: date=YYYY-MM-DD, time=HH:MM (24h local), lat/lon decimal degrees, timezone=IANA string.
  If user gives a city name only: call asterwise_geocode for its latitude, longitude and timezone.
  Unknown birth time: omit time where it is optional (never pass '00:00', which is read as midnight). Tools that need the exact time mark time as required: ask the user instead of guessing.
  All tools support response_format=json (structured) or response_format=markdown (human-readable).
  """,
    lifespan=lifespan,
)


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
_mcp_asgi = mcp.http_app(transport="streamable-http")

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
        host=host,
        port=port,
    )
