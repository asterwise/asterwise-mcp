"""The tool list sent to clients stays small and explains every input once.

Claude's directory refused our listing on 2026-12-22: its text and the tool
list may take 250 KB together, one tool 100 KB, and schemas may not nest very
deep. The list was 283 KB. The limits below leave room for the listing text
and for clients that write JSON with spaces."""
from __future__ import annotations

import asyncio
import json
import re

from fastmcp import Client

from input_notes import INPUT_NOTES
from runtime import FULL_TOOL_DESCRIPTIONS
from server import mcp

MAX_DESCRIPTION_CHARS = 1_800
MAX_TOOLS_LIST_BYTES = 220_000  # as sent; shorten a text before raising this, 250 KB is Claude's hard limit
MAX_TOOL_BYTES = 5_000
MAX_SCHEMA_DEPTH = 9


def _tools():
    async def _load():
        async with Client(mcp) as c:
            return [t.model_dump(mode="json") for t in await c.list_tools()]
    return asyncio.run(_load())


def _wire_bytes(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def _wire_tools() -> list[dict]:
    async def _load():
        async with Client(mcp) as c:
            return (await c.list_tools_mcp()).tools
    return [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in asyncio.run(_load())]


def _depth(value) -> int:
    if not isinstance(value, (dict, list)):
        return 0
    return 1 + max((_depth(v) for v in (value.values() if isinstance(value, dict) else value)), default=0)


def test_every_description_is_compact():
    tools = _tools()
    assert len(tools) == 120
    for t in tools:
        assert len(t["description"]) <= MAX_DESCRIPTION_CHARS, (t["name"], len(t["description"]))
        for section in ("INPUT CONTRACT", "OUTPUT CONTRACT", "ERROR CONTRACT", "SECTION:"):
            assert section not in t["description"], (t["name"], section)
        assert t["name"] in FULL_TOOL_DESCRIPTIONS, t["name"]


def test_tool_list_fits_the_directory_limit():
    tools = _wire_tools()
    total = _wire_bytes(tools)
    assert total <= MAX_TOOLS_LIST_BYTES, f"tools/list is {total:,} bytes"
    assert len(json.dumps(tools)) <= 235_000  # the same list written with spaces
    for t in tools:
        assert _wire_bytes(t) <= MAX_TOOL_BYTES, (t["name"], _wire_bytes(t))
        assert _depth(t["inputSchema"]) <= MAX_SCHEMA_DEPTH, (t["name"], _depth(t["inputSchema"]))


def test_input_notes_belong_to_real_tools_and_are_sent():
    sent = {t["name"]: t["description"] for t in _tools()}
    for name, note in INPUT_NOTES.items():
        assert f"INPUT NOTE: {note}" in sent[name], name
    assert sum("INPUT NOTE:" in text for text in sent.values()) == len(INPUT_NOTES)


def test_response_format_is_optional_everywhere():
    for t in _tools():
        assert "response_format" not in t["inputSchema"].get("required", []), t["name"]


def test_no_doubled_words_in_tool_text():
    # "the classical classical Vimshottari timeline" shipped on the dasha
    # tool and its docs page until 2026-10-04.
    doubled = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.IGNORECASE)
    texts = dict(FULL_TOOL_DESCRIPTIONS)
    for t in _tools():
        texts[f"{t['name']} (schema)"] = json.dumps(t["inputSchema"])
    found = {name: m.group(0) for name, text in texts.items() if (m := doubled.search(text))}
    assert found == {}


def _section(text: str, name: str) -> str:
    m = re.search(r"SECTION: " + name + r"\n(.*?)(?=\nSECTION: |\Z)", text, re.S)
    return m.group(1) if m else ""


def _input_names(schema: dict) -> set[str]:
    names = set(schema.get("properties", {}))
    for prop in schema.get("properties", {}).values():
        names |= set(prop.get("properties", {}))  # fields inside birth, person1, ...
    for definition in schema.get("$defs", {}).values():
        names |= set(definition.get("properties", {}))
    return names


def test_output_contract_lines_name_their_field():
    # "(string — methodology note)" with no field name shipped on the Saham
    # and Harsha Bala tools until 2026-10-05; the API returns no such field.
    unnamed = re.compile(r"^\s*\((string|int|float|bool|array|object)\b")
    found = [
        (name, line)
        for name, text in FULL_TOOL_DESCRIPTIONS.items()
        for line in _section(text, "OUTPUT CONTRACT").splitlines()
        if unnamed.match(line)
    ]
    assert found == []


def test_input_contract_names_real_parameters():
    # The Saham and Harsha Bala tools documented "target_year (required int)"
    # while the tool parameter is year (sent upstream as target_year).
    found = []
    for t in _tools():
        allowed = _input_names(t["inputSchema"])
        for line in _section(FULL_TOOL_DESCRIPTIONS[t["name"]], "INPUT CONTRACT").splitlines():
            m = re.match(r"\s*([a-z_][a-z0-9_]*) \((required|optional)", line)
            if m and m.group(1) not in allowed:
                found.append((t["name"], m.group(1)))
    assert found == []
