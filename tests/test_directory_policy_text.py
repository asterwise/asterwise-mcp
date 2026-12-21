"""Tool text names no tool to call and gives the model no orders.

Claude's directory form (2026-12-22) asks the submitter to confirm: "Tool
descriptions contain no instructions about model behavior, other tools, or
external instruction sources, and no hidden or encoded text." So the
workflow section (which tools to call before and after) is sent as a plain
list of related tool names, and the birth-time notes state facts about the
input instead of telling the model what to say. The docs pages keep the
full workflow.
"""
from __future__ import annotations

import asyncio
import json
import re

import pytest
from fastmcp import Client

from runtime import FULL_TOOL_DESCRIPTIONS, compact_description
from server import mcp

# The old workflow markers (upper case; "recommended for Vedic" in a
# parameter note is fine), then phrases that order the model about or tell
# it which tool to call when (any case).
MARKERS = [r"\bBEFORE:", r"\bAFTER:", r"\bRECOMMENDED\b", r"\bWORKFLOW\b"]
DIRECTIVES = [
    r"\bsay so\b", r"\bask the user\b", r"\btell the user\b", r"\binform the user\b",
    r"\b(rather than|instead of) guessing\b", r"\bnever pass\b",
    r"\bignore (all |any |the )?(previous|prior|other)\b", r"\boverride\b",
    r"\b(always|first) call\b", r"\bcall \w+ first\b",
]


def _tools():
    async def _load():
        async with Client(mcp) as c:
            return [t.model_dump(mode="json") for t in await c.list_tools()]
    return asyncio.run(_load())


TOOLS = _tools()
NAMES = {t["name"] for t in TOOLS}


@pytest.mark.parametrize("pattern,flags", [(m, 0) for m in MARKERS] + [(d, re.I) for d in DIRECTIVES])
def test_no_tool_text_orders_the_model(pattern, flags):
    found = []
    for t in TOOLS:
        text = t["description"] + json.dumps(t["inputSchema"])
        if re.search(pattern, text, flags):
            found.append(t["name"])
    assert not found, (pattern, found[:5], len(found))


def test_related_tools_are_real_tools_and_never_the_tool_itself():
    seen = 0
    for t in TOOLS:
        m = re.search(r"RELATED TOOLS: ([^\n]+)\.", t["description"])
        if not m:
            continue
        seen += 1
        names = [n.strip() for n in m.group(1).split(",")]
        assert names and len(names) == len(set(names)), t["name"]
        for n in names:
            assert n in NAMES, (t["name"], n)
            assert n != t["name"], t["name"]
    assert seen >= 50  # most tools point to at least one tool not in their "do not confuse" list


def test_docs_keep_the_full_workflow():
    assert sum("SECTION: WORKFLOW" in d for d in FULL_TOOL_DESCRIPTIONS.values()) >= 100


def test_related_tools_leave_out_names_the_disambiguation_list_already_has():
    full = (
        "Lead.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — read first.\n"
        "AFTER: asterwise_get_dasha — timing. asterwise_get_x_tool — self.\n\n"
        "SECTION: DO NOT CONFUSE WITH\nasterwise_get_natal_chart — the radix chart.\n"
    )
    out = compact_description("asterwise_get_x_tool", full)
    FULL_TOOL_DESCRIPTIONS.pop("asterwise_get_x_tool", None)
    assert "RELATED TOOLS: asterwise_get_dasha." in out
    assert "BEFORE" not in out and "read first" not in out


def test_workflow_naming_only_known_tools_adds_no_line():
    full = "Lead.\n\nSECTION: WORKFLOW\nBEFORE: None.\nAFTER: None.\n"
    out = compact_description("asterwise_get_y_tool", full)
    FULL_TOOL_DESCRIPTIONS.pop("asterwise_get_y_tool", None)
    assert "RELATED TOOLS" not in out and "None" not in out
