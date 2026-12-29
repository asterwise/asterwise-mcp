"""The Claude plugin in claude-plugin/ must match the server it points at.

The directory publishes this folder as it is, and nothing else would notice a renamed tool,
a wrong argument or a broken manifest until a user met it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastmcp import Client

from server import mcp

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "claude-plugin"
SKILLS = sorted((PLUGIN / "skills").glob("*/SKILL.md"))
MANIFEST = json.loads(
    (PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
)
README = (PLUGIN / "README.md").read_text(encoding="utf-8")
TOOL_NAME = re.compile(r"asterwise_[a-z0-9_]+")
IN_BACKTICKS = re.compile(r"`([^`\n]+)`")
# The only words in backticks that are neither a tool nor an argument.
OTHER_WORDS = {"/mcp"}


def _front_matter(path: Path) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.DOTALL)
    assert match, f"{path} has no front matter"
    return dict(line.split(": ", 1) for line in match.group(1).splitlines())


def _arguments(schema: object) -> dict[str, list[str]]:
    """Every argument of a tool, nested ones included, with its allowed values if it has a fixed list."""
    found: dict[str, list[str]] = {}
    if isinstance(schema, dict):
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for name, value in properties.items():
                found[name] = (
                    value.get("enum") or value.get("items", {}).get("enum") or []
                )
        for value in schema.values():
            found |= _arguments(value)
    elif isinstance(schema, list):
        for value in schema:
            found |= _arguments(value)
    return found


@pytest.fixture
async def tools() -> dict[str, dict[str, list[str]]]:
    async with Client(mcp) as client:
        return {
            tool.name: _arguments(tool.inputSchema)
            for tool in await client.list_tools()
        }


def test_manifest_has_what_the_directory_reads() -> None:
    assert MANIFEST["name"] == "asterwise"
    assert re.fullmatch(r"\d+\.\d+\.\d+", MANIFEST["version"])
    assert (
        MANIFEST["description"]
        and MANIFEST["author"]["name"]
        and MANIFEST["license"] == "MIT"
    )
    for field in (
        "documentationUrl",
        "supportUrl",
        "privacyPolicyUrl",
        "termsOfServiceUrl",
    ):
        assert MANIFEST[field].startswith("https://")
    # One logo everywhere; the phone apps need the width and height in the file.
    icon = (PLUGIN / MANIFEST["icon"]).read_text(encoding="utf-8")
    assert icon == (ROOT / "assets" / "logo.svg").read_text(encoding="utf-8")
    assert re.search(r'<svg [^>]*width="\d+" height="\d+"', icon)


def test_connector_is_the_same_as_the_server_config() -> None:
    plugin = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))
    assert plugin == json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert plugin["mcpServers"] == {
        "asterwise": {"type": "http", "url": "https://mcp.asterwise.com/mcp"}
    }


def test_folder_holds_only_the_files_we_publish() -> None:
    files = {
        path.relative_to(PLUGIN).as_posix()
        for path in PLUGIN.rglob("*")
        if path.is_file()
    }
    skills = {path.relative_to(PLUGIN).as_posix() for path in SKILLS}
    assert files == skills | {
        ".claude-plugin/plugin.json",
        ".mcp.json",
        "LICENSE",
        "README.md",
        ".claude-plugin/icon.svg",
    }


@pytest.mark.parametrize("path", SKILLS, ids=lambda path: path.parent.name)
def test_skill_front_matter(path: Path) -> None:
    front = _front_matter(path)
    assert set(front) == {"name", "description"}
    assert front["name"] == path.parent.name
    assert len(front["description"]) <= 1024
    assert "Asterwise" in front["description"]
    # Written without quotes, so a colon or a hash with a space beside it would break the YAML.
    assert not re.search(r":\s|\s#|^[^A-Za-z]", front["description"])


@pytest.mark.parametrize(
    ("skill", "words"),
    [
        ("kundli-matching", ["kundli", "marriage", "guna milan", "Mangal dosha", "porutham", "horoscope", "compatibility"]),
        ("numerology", ["numerology", "Life Path", "mulank", "bhagyank", "lucky number", "angel number"]),
        ("panchang-and-muhurta", ["panchang", "Rahu Kaal", "choghadiya", "festival", "vrat", "eclipse", "shubh muhurat"]),
        ("tarot", ["tarot reading", "card of the day", "yes or no", "love", "career"]),
        ("vedic-birth-chart", ["birth chart", "kundli", "janam patri", "dasha", "Sade Sati", "manglik", "rashifal", "jyotish"]),
        ("western-astrology", ["Western", "birth chart", "rising sign", "transits", "synastry", "zodiac", "daily", "Sun sign horoscope"]),
    ],
)
def test_main_words_stand_where_the_directory_search_reads(skill: str, words: list[str]) -> None:
    # The listing shows and searches only the first 200 characters of a skill's description.
    start = _front_matter(PLUGIN / "skills" / skill / "SKILL.md")["description"][:200]
    assert [word for word in words if word not in start] == []


@pytest.mark.parametrize("path", SKILLS, ids=lambda path: path.parent.name)
async def test_skill_names_only_real_tools_and_arguments(
    path: Path, tools: dict[str, dict[str, list[str]]]
) -> None:
    text = path.read_text(encoding="utf-8")
    named = set(TOOL_NAME.findall(text))
    assert named, "a skill that names no tool cannot calculate anything"
    assert named <= set(tools), f"unknown tools: {sorted(named - set(tools))}"
    for line in text.splitlines():
        # An argument in the same line as a tool must belong to that tool, elsewhere to any tool of the skill.
        here = set(TOOL_NAME.findall(line)) or named
        allowed: dict[str, list[str]] = {}
        for tool in here:
            allowed |= tools[tool]
        if "asterwise_geocode" in here:  # its answer is what the other tools take
            allowed |= {name: [] for name in ("lat", "lon", "timezone")}
        for word in IN_BACKTICKS.findall(line):
            if word in OTHER_WORDS or TOOL_NAME.fullmatch(word):
                continue
            argument, _, value = word.partition(": ")
            assert argument in allowed, f"unknown argument `{argument}` in: {line}"
            if value and allowed[argument]:
                values = json.loads(value) if value.startswith("[") else [value]
                assert set(values) <= set(allowed[argument]), (
                    f"value not in the schema: {line}"
                )


def test_matching_keeps_the_groom_first() -> None:
    text = (PLUGIN / "skills" / "kundli-matching" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "Pass the groom as `person1` and the bride as `person2`" in text


async def test_muhurta_events_are_the_ones_the_tool_knows(
    tools: dict[str, dict[str, list[str]]],
) -> None:
    words = {
        "marriage": "marriage",
        "griha_pravesh": "griha pravesh",
        "business": "business",
        "travel": "travel",
        "naming_ceremony": "naming",
        "vehicle_purchase": "buying a vehicle",
        "property_purchase": "property",
        "mundan": "mundan",
        "annaprashan": "annaprashan",
        "upanayana": "upanayana",
        "vidyarambha": "vidyarambha",
    }
    assert set(words) == set(tools["asterwise_get_muhurta"]["activity"])
    text = (PLUGIN / "skills" / "panchang-and-muhurta" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    listed = re.search(r"knows these events: ([^.]+)\.", text)
    assert listed and [part for part in re.split(r", | and ", listed.group(1))] == [
        "marriage", "griha pravesh", "business", "travel", "naming", "buying a vehicle or property",
        "mundan", "annaprashan", "upanayana", "vidyarambha",
    ]  # fmt: skip
    assert all(word in listed.group(1) for word in words.values())


async def test_the_tools_said_to_need_a_birth_time_do() -> None:
    text = (PLUGIN / "skills" / "vedic-birth-chart" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    line = next(
        line for line in text.splitlines() if "do not work without a birth time" in line
    )
    async with Client(mcp) as client:
        needs_time = {
            tool.name
            for tool in await client.list_tools()
            if "time"
            in tool.inputSchema["properties"].get("birth", {}).get("required", [])
        }
    assert set(TOOL_NAME.findall(line)) == set(TOOL_NAME.findall(text)) & needs_time


async def test_readme_is_a_listing_page(tools: dict[str, dict[str, list[str]]]) -> None:
    assert len(README.split()) >= 150, (
        "the directory shows the README as the description"
    )
    assert re.findall(r"(\d+) tools", README) == [str(len(tools))]
    assert len(SKILLS) == 6 and "**Six skills**" in README
    assert (
        "https://mcp.asterwise.com/mcp" in README
        and "https://asterwise.com/privacy/" in README
    )
