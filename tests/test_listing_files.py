"""The files that outside lists read: the MCP Registry entry and the Gemini extension."""

from __future__ import annotations

import json
from pathlib import Path

from server import SERVER_VERSION

ROOT = Path(__file__).parent.parent
REGISTRY = json.loads((ROOT / "server.json").read_text())
GEMINI = json.loads((ROOT / "gemini-extension.json").read_text())


def test_one_version_everywhere():
    assert REGISTRY["version"] == GEMINI["version"] == SERVER_VERSION


def test_the_registry_entry_lets_people_sign_in():
    """A listed Authorization header makes apps ask for an API key; without it they open the sign-in."""
    (remote,) = REGISTRY["remotes"]
    assert remote == {"type": "streamable-http", "url": "https://mcp.asterwise.com/mcp"}
    assert GEMINI["mcpServers"]["asterwise"]["httpUrl"] == remote["url"]


def test_the_registry_takes_at_most_100_characters():
    assert len(REGISTRY["description"]) <= 100
