"""The tool list as clients receive it: every fact once, nothing empty.

Claude's directory refuses a listing whose text and tool list pass 250 KB
together (2026-12-22: ours was 283 KB). This middleware changes only what
tools/list and the server card show. Calls are untouched:

- outputSchema is left out. Every tool returns one string, so the schema said
  only ``{"result": string}``. Answers still carry structuredContent, so a
  client that remembers the old list keeps working.
- An optional input reads as its own type, not as "that type or null". Leaving
  it out has always been the way to skip it, and a null is still accepted.
"""

from __future__ import annotations

from typing import Any

from fastmcp.server.middleware import Middleware

_NULL = {"type": "null"}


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


class CompactToolList(Middleware):
    async def on_list_tools(self, context, call_next):
        return [
            tool.model_copy(
                update={"output_schema": None, "parameters": without_null_unions(tool.parameters)}
            )
            for tool in await call_next(context)
        ]
