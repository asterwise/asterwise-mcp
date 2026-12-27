"""Tool runtime: MCP errors, auth, formatting, validation helpers."""

from __future__ import annotations

import os
import json
import re
import logging
from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import Any, NoReturn

from fastmcp import Context
from fastmcp.server.dependencies import get_http_headers
from mcp.shared.exceptions import McpError
from mcp.types import INVALID_PARAMS, INTERNAL_ERROR, ErrorData, ToolAnnotations
from pydantic import ValidationError

import httpx

from auth import extract_api_key
from errors import (
    AsterwiseAPIError,
    AsterwiseMCPError,
    TokenExpiredError,
    TokenInvalidError,
    name_tools_for_routes,
)
from input_notes import INPUT_NOTES
from models import ResponseFormat
from observability import HANDLED_LOGGER_NAME, capture_tool_failure
from old_names import without_old_names

logger = logging.getLogger("asterwise_mcp.runtime")
# Stdout only: these lines sit next to an explicit, tagged Sentry capture.
handled_logger = logging.getLogger(HANDLED_LOGGER_NAME)

STANDARD_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

REPORT_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)

# Keys that must never appear in tool results (identity, infra, debugging).
_RESPONSE_LEAK_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "raw_key",
        "x_api_key",
        "key_id",
        "userid",
        "user_id",
        "account_id",
        "accountid",
        "request_id",
        "requestid",
        "engine_version",
        "engineversion",
        "sentry_id",
        "sentry_event_id",
        "sentryid",
        "traceback",
        "stack_trace",
        "stacktrace",
        "upstream_url",
        "upstreamurl",
        "internal_url",
        "internalurl",
    }
)


def scrub_tool_payload(obj: Any) -> Any:
    """Drop identity/infra leak keys from nested payloads; keep calculation fields."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower().replace("-", "_") in _RESPONSE_LEAK_KEYS:
                continue
            out[k] = scrub_tool_payload(v)
        return out
    if isinstance(obj, list):
        return [scrub_tool_payload(item) for item in obj]
    return obj


def tool_error(message: str, code: int = INTERNAL_ERROR) -> NoReturn:
    """
    Raise a proper MCP protocol error.
    This function never returns — it always raises.
    Use for upstream API errors, unexpected failures.
    """
    raise McpError(ErrorData(code=code, message=message))


def invalid_params(message: str) -> NoReturn:
    """
    Raise MCP invalid params error.
    This function never returns — it always raises.
    Use for bad input detected before calling upstream.
    """
    raise McpError(ErrorData(code=INVALID_PARAMS, message=message))


def raise_validation_error(exc: ValidationError) -> NoReturn:
    """Convert Pydantic ValidationError to MCP invalid_params."""
    first = exc.errors()[0]
    loc = first.get("loc", ())
    field = " -> ".join(str(x) for x in loc)
    msg = first.get("msg", "")
    invalid_params(f"Invalid '{field}': {msg}")


def unexpected_tool_error(tool_name: str, exc: BaseException) -> NoReturn:
    """Unexpected exception inside a tool handler (no stack / internal detail leak)."""
    upstream = isinstance(exc, (httpx.TimeoutException, httpx.ConnectError))
    handled_logger.error(
        "unexpected_tool_error",
        exc_info=exc,
        extra={"tool": tool_name, "error_type": type(exc).__name__},
    )
    capture_tool_failure(
        tool_name,
        exc,
        failure="upstream" if upstream else "crash",
        upstream_status=("timeout" if isinstance(exc, httpx.TimeoutException) else "connect_error")
        if upstream else None,
    )
    tool_error(
        f"Unexpected error in {tool_name}. Retry the request or check status.asterwise.com."
    )


# Full tool descriptions (with output/error contracts) are kept here for the
# docs exporter; the description sent to MCP clients is the compact form.
FULL_TOOL_DESCRIPTIONS: dict[str, str] = {}

_KEEP_SECTIONS = ("DO NOT CONFUSE WITH",)
_TOOL_NAME = re.compile(r"\basterwise_[a-z0-9_]+")


def _related_tools(tool_name: str, workflow: str, named_apart: str) -> list[str]:
    """Tool names the workflow section points to, minus this tool and any the
    disambiguation list already names."""
    names: list[str] = []
    for name in _TOOL_NAME.findall(workflow):
        if name == tool_name or name in names or re.search(rf"\b{name}\b", named_apart):
            continue
        names.append(name)
    return names
TOOL_DOCS_BASE_URL = "https://docs.asterwise.com/mcp/tools/"


def tool_doc_url(tool_name: str) -> str:
    slug = tool_name.removeprefix('asterwise_').replace('_', '-')
    return f"{TOOL_DOCS_BASE_URL}{slug}/"


def compact_description(tool_name: str, full: str) -> str:
    """
    Reduce a tool description to what an agent needs to choose and call the
    tool: the lead paragraph, the related tools, the input note and the
    disambiguation list. The input contract, output contract, error contract,
    response-format boilerplate and compute class are on the per-tool docs
    page. The full text is retained in FULL_TOOL_DESCRIPTIONS for
    scripts/export_tool_docs.py.

    Inputs are explained once, in the note beside each parameter. What those
    notes cannot carry is in input_notes.INPUT_NOTES.

    The WORKFLOW section (which tools to call before and after this one) is
    sent only as "RELATED TOOLS: <names>". Directory policies (Claude's among
    them) ask that a description not tell the model which other tools to
    call; the docs page keeps the full workflow.
    """
    FULL_TOOL_DESCRIPTIONS[tool_name] = full
    # Section headers are "SECTION: NAME" and may carry a parenthetical
    # qualifier, e.g. "SECTION: OUTPUT CONTRACT (single date)".
    parts = re.split(r"\n\s*SECTION: ([A-Z][A-Z ]*(?:\([^)\n]*\))?)\s*\n", "\n\n" + full)
    lead = parts[0].strip()
    sections = [(parts[i].strip(), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
    named_apart = " ".join(b for t, b in sections if t.split(" (")[0] == "DO NOT CONFUSE WITH")
    kept: list[str] = [lead] if lead else []
    for title, body in sections:
        base = title.split(" (")[0]
        if base == "WORKFLOW":
            related = _related_tools(tool_name, body, named_apart)
            if related:
                kept.append("RELATED TOOLS: " + ", ".join(related) + ".")
        elif base in _KEEP_SECTIONS and body:
            kept.append(f"{title}: {body}")
    if tool_name in INPUT_NOTES:
        kept.insert(1, f"INPUT NOTE: {INPUT_NOTES[tool_name]}")
    return "\n\n".join(kept)


def _report_upstream_failure(tool_name: str, exc: AsterwiseMCPError) -> None:
    """Report API failures that survived the retries; client errors stay quiet.

    4xx (bad input, auth, rate limit) is the caller's to fix and is returned
    to the model as a tool error. 5xx means the API itself failed.
    """
    if not isinstance(exc, AsterwiseAPIError):
        return
    status = exc.status_code
    if status is not None and status < 500:
        return
    handled_logger.warning(
        "upstream_api_error",
        extra={"tool": tool_name, "status": status, "api_request_id": exc.api_request_id},
    )
    capture_tool_failure(
        tool_name,
        exc,
        failure="upstream",
        upstream_status=status,
        api_request_id=exc.api_request_id,
    )


# The tool whose handler is running, set by tool_guard. format_tool_result reads
# it, so a rule kept per tool (old_names.py) holds without each tool calling it.
_current_tool: ContextVar[str | None] = ContextVar("current_tool", default=None)


class _ToolGuard:
    """See tool_guard()."""

    __slots__ = ("tool_name", "_token")

    def __init__(self, tool_name: str) -> None:
        self.tool_name = tool_name
        self._token: Token[str | None] | None = None

    async def __aenter__(self) -> "_ToolGuard":
        self._token = _current_tool.set(self.tool_name)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        if self._token is not None:
            _current_tool.reset(self._token)
            self._token = None
        if exc is None:
            return False
        if isinstance(exc, McpError):
            return False  # already a protocol error: propagate untouched
        if isinstance(exc, AsterwiseMCPError):
            _report_upstream_failure(self.tool_name, exc)
            tool_error(str(exc))
        if isinstance(exc, ValidationError):
            raise_validation_error(exc)
        if isinstance(exc, Exception):
            unexpected_tool_error(self.tool_name, exc)
        return False  # BaseException (cancellation etc.): propagate


def tool_guard(tool_name: str) -> _ToolGuard:
    """
    Error boundary shared by every tool handler.

    Use as ``async with tool_guard("asterwise_get_x"):`` around the handler
    body. Maps exceptions to MCP errors exactly as the historical per-tool
    try/except ladder did:

      McpError            -> re-raised as is
      AsterwiseMCPError   -> INTERNAL_ERROR with the upstream message
      ValidationError     -> INVALID_PARAMS naming the offending field
      any other Exception -> INTERNAL_ERROR "Unexpected error in <tool>",
                             logged with the traceback, no detail leaked
    """
    return _ToolGuard(tool_name)


async def require_api_key(ctx: Context | None = None) -> str:
    """
    Return the Asterwise API key for this request.

    Primary: ``get_http_headers()`` (FastMCP streamable HTTP).
    Secondary: ContextVar from ``APIKeyMiddleware``.
    Tertiary: ``ctx.request_context.request`` headers (stdio / tests).
    """
    from context import get_request_api_key

    api_key = None
    source: str | None = None

    try:
        headers = dict(
            get_http_headers(
                include={"authorization", "x-api-key"},
            )
        )
        headers_lower = {k.lower(): v for k, v in headers.items()}
        logger.debug(
            "auth_headers_received",
            extra={
                "header_keys": list(headers_lower.keys()),
                "has_authorization": "authorization" in headers_lower,
                "has_x_api_key": "x-api-key" in headers_lower,
            },
        )
        api_key = extract_api_key(headers_lower)
        if api_key:
            source = "http_headers"
    except (TokenExpiredError, TokenInvalidError) as e:
        raise McpError(
            ErrorData(code=INVALID_PARAMS, message=str(e))
        ) from e
    except Exception as e:
        logger.debug(
            "get_http_headers_failed",
            extra={"error": str(e)},
        )

    if not api_key:
        api_key = get_request_api_key()
        if api_key:
            source = "contextvar"

    if not api_key and ctx is not None:
        try:
            rc = ctx.request_context
            if rc and rc.request:
                headers = dict(rc.request.headers)
                headers_lower = {k.lower(): v for k, v in headers.items()}
                api_key = extract_api_key(headers_lower)
                if api_key:
                    source = "ctx_request"
        except (TokenExpiredError, TokenInvalidError) as e:
            raise McpError(
                ErrorData(code=INVALID_PARAMS, message=str(e))
            ) from e
        except Exception:
            pass

    if not api_key:
        # Quaternary: process environment. This is how stdio deployments
        # (Glama hosting, a local `python stdio.py`) supply the key, since
        # there are no per-request HTTP headers on that transport.
        env_key = os.getenv("ASTERWISE_API_KEY", "").strip()
        if env_key:
            api_key = env_key
            source = "env"

    if api_key:
        logger.debug(
            "require_api_key_result",
            extra={"has_key": True, "source": source},
        )

    if not api_key:
        raise McpError(
            ErrorData(
                code=INVALID_PARAMS,
                message=(
                    "No API key provided. "
                    "Pass X-API-Key header or "
                    "Authorization: Bearer <token>, "
                    "or set ASTERWISE_API_KEY when running over stdio. "
                    "Get a free key at "
                    "asterwise.com/dashboard"
                ),
            )
        )

    return api_key


_DEDUPE_MIN_CHARS = 240


def dedupe_long_strings(obj: Any, *, min_chars: int = _DEDUPE_MIN_CHARS) -> Any:
    """
    Replace repeated long strings with a pointer to their first occurrence.

    Upstream payloads carry interpretive essays that repeat verbatim: a
    Vimshottari tree at two levels holds the same nine planet summaries in
    ~90 places (300 KB); a natal chart repeats the same house-system note per
    planet. Agents pay for every copy. The first occurrence is kept intact;
    later identical strings become "(identical to <path>)". Short strings and
    everything else are untouched, so calculation fields never change.
    """
    seen: dict[str, str] = {}

    def walk(node: Any, path: str) -> Any:
        if isinstance(node, dict):
            return {k: walk(v, f"{path}.{k}" if path else str(k)) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, f"{path}[{i}]") for i, v in enumerate(node)]
        if isinstance(node, str) and len(node) >= min_chars:
            first = seen.get(node)
            if first is not None:
                return f"(identical to {first})"
            seen[node] = path
        return node

    return walk(obj, "")


# Claude.ai and Claude Desktop take about 150,000 characters of one tool
# result (Claude Code about 25,000 tokens and saves the rest to a file).
# Every answer is kept under this, with a margin.
RESULT_CHAR_BUDGET = 140_000


def ensure_fits(text: str, how_to_narrow: str) -> str:
    """Return ``text``, or refuse it with how to ask for less when it is too big for a chat app.

    A refusal names the size and the inputs that narrow the answer, so the
    agent can ask again; an over-long result would be cut off or dropped
    by the client with no explanation.
    """
    if len(text) <= RESULT_CHAR_BUDGET:
        return text
    invalid_params(
        f"This answer would be {len(text):,} characters, more than the "
        f"{RESULT_CHAR_BUDGET:,} a chat app takes in one tool result. {how_to_narrow}"
    )


def format_tool_result(
    data: dict[str, Any],
    response_format: ResponseFormat,
    to_markdown: Callable[[dict[str, Any]], str],
) -> str:
    """Return JSON or markdown per tool contract (leak keys scrubbed, long repeats deduplicated).

    Fields the API sends under an old and a new name are shown once in
    markdown, under the new name (see old_names.py). They go before the
    long repeats are looked for: the first copy is the one that stays, and it
    must not be the old one.

    JSON is indented for reading; when that would not fit in one tool
    result, the same JSON is sent without the indentation (whitespace is
    about a third of a deep tree).
    """
    scrubbed = scrub_tool_payload(data)
    if response_format != ResponseFormat.JSON:
        scrubbed = without_old_names(_current_tool.get(), scrubbed)
    cleaned = dedupe_long_strings(scrubbed)
    if not isinstance(cleaned, dict):
        cleaned = {"data": cleaned}
    if response_format == ResponseFormat.JSON:
        text = json.dumps(cleaned, indent=1, default=str)
        if len(text) > RESULT_CHAR_BUDGET:
            text = json.dumps(cleaned, separators=(",", ":"), default=str)
        return text
    return name_tools_for_routes(to_markdown(cleaned))


def drop_keys(obj: Any, keys: frozenset[str]) -> Any:
    """``obj`` without the given keys, at any depth."""
    if isinstance(obj, dict):
        return {k: drop_keys(v, keys) for k, v in obj.items() if k not in keys}
    if isinstance(obj, list):
        return [drop_keys(v, keys) for v in obj]
    return obj


def _inline(obj: Any) -> str:
    """One-line rendering of a value: ``key value; key value`` for an object."""
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "yes" if obj else "no"
    if isinstance(obj, dict):
        if not obj:
            return "(none)"
        return "; ".join(
            f"{k} ({_inline(v)})" if isinstance(v, dict) and v else f"{k} {_inline(v)}"
            for k, v in obj.items()
        )
    if isinstance(obj, list):
        if not obj:
            return "(none)"
        return " | ".join(_inline(v) for v in obj)
    return str(obj)


def row_markdown(title: str, data: dict[str, Any], rows_key: str, row_title_key: str) -> str:
    """Markdown for a payload that is mostly a long list of similar objects (one per day, say).

    Every field of every row is shown: one heading per row, one line per
    field, nested objects inline. Lists of objects get one line per item.
    About half the size of ``structured_markdown`` for the same data.
    """
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    rows = inner.get(rows_key) if isinstance(inner, dict) else None
    if not isinstance(rows, list):
        return structured_markdown(title, data)
    lines = [f"## {title}", ""]
    head = {k: v for k, v in inner.items() if k != rows_key}
    if head:
        lines.append(_inline(head))
        lines.append("")
    for row in rows:
        if not isinstance(row, dict):
            lines.append(f"- {_inline(row)}")
            continue
        lines.append(f"### {row.get(row_title_key, '')}")
        for k, v in row.items():
            if k == row_title_key:
                continue
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                lines.append(f"- {k}:")
                lines.extend(f"  - {_inline(x)}" for x in v)
            else:
                lines.append(f"- {k}: {_inline(v)}")
        lines.append("")
    return "\n".join(lines)


def is_id_twin(key: str, siblings: dict[str, Any]) -> bool:
    """True for ``planet_id`` beside ``planet``, ``type_ids`` beside ``types``: the name says the same."""
    if key.endswith("_ids"):
        stem = key[: -len("_ids")]
        return bool(siblings.get(f"{stem}s") or siblings.get(stem))
    return key.endswith("_id") and siblings.get(key[: -len("_id")]) not in (None, "")


def without_ids_and_nulls(data: Any) -> Any:
    """The answer without the ids whose name stands beside them and without nulls, for reading.

    An empty list stays: "missing numbers: (empty)" is an answer. The JSON answer keeps every field.
    """
    if isinstance(data, dict):
        return {k: without_ids_and_nulls(v) for k, v in data.items() if v is not None and not is_id_twin(k, data)}
    return [without_ids_and_nulls(v) for v in data] if isinstance(data, list) else data


def structured_markdown(
    title: str, data: dict[str, Any], labels: dict[str, str] | None = None
) -> str:
    """Readable markdown for arbitrary nested API payloads.

    ``labels`` overrides the label printed for a key wherever it appears, for
    fields whose name alone would mislead a reader (the key itself, and the
    JSON output, are unchanged).
    """
    lines = [f"## {title}", ""]
    lines.append(_md_value(data, labels=labels or {}))
    return "\n".join(lines)


def _md_value(obj: Any, depth: int = 0, labels: dict[str, str] | None = None) -> str:
    labels = labels or {}
    indent = "  " * depth
    if obj is None:
        return "*null*"
    if isinstance(obj, bool):
        return "Yes" if obj else "No"
    if isinstance(obj, (int, float, str)):
        return str(obj)
    if isinstance(obj, dict):
        parts: list[str] = []
        for k, v in obj.items():
            label = labels.get(str(k)) or str(k).replace("_", " ").title()
            if isinstance(v, (dict, list)):
                parts.append(f"{indent}- **{label}**")
                parts.append(_md_value(v, depth + 1, labels))
            else:
                parts.append(f"{indent}- **{label}**: {_md_value(v, depth, labels)}")
        return "\n".join(parts)
    if isinstance(obj, list):
        if not obj:
            return f"{indent}*(empty)*"
        parts = []
        for i, item in enumerate(obj):
            if isinstance(item, dict):
                parts.append(f"{indent}- **Item {i + 1}**")
                parts.append(_md_value(item, depth + 1, labels))
            else:
                parts.append(f"{indent}- {_md_value(item, depth, labels)}")
        return "\n".join(parts)
    return str(obj)
