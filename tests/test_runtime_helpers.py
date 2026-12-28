"""format_tool_result, structured_markdown, markdown helpers."""

from __future__ import annotations

from models import ResponseFormat
from runtime import format_tool_result, structured_markdown


def test_format_tool_result_json() -> None:
    out = format_tool_result({"x": 1}, ResponseFormat.JSON, lambda d: "md")
    assert '"x": 1' in out


def test_format_tool_result_scrubs_leak_keys() -> None:
    payload = {
        "success": True,
        "data": {"planets": [{"planet": "Sun"}], "request_id": "abc", "account_id": "u1"},
        "api_key": "secret",
        "engine_version": "9.9",
    }
    out = format_tool_result(payload, ResponseFormat.JSON, lambda d: "md")
    assert "secret" not in out
    assert "request_id" not in out
    assert "account_id" not in out
    assert "engine_version" not in out
    assert "Sun" in out
    assert '"success": true' in out


def test_format_tool_result_markdown() -> None:
    out = format_tool_result({"a": 1}, ResponseFormat.MARKDOWN, lambda d: "## Hi")
    assert out == "## Hi"


def test_structured_markdown_nested() -> None:
    md = structured_markdown(
        "T",
        {
            "flag": True,
            "n": 0,
            "nested": {"k": "v"},
            "items": [1, {"a": 2}],
            "empty": [],
        },
    )
    assert "## T" in md
    assert "Yes" in md
    assert "Nested" in md or "nested" in md.lower()
    assert "empty" in md.lower() or "(empty)" in md


def test_structured_markdown_label_override_applies_at_any_depth() -> None:
    md = structured_markdown(
        "T",
        {"year_lord": "Venus", "nested": {"year_lord": "Venus"}, "rows": [{"year_lord": "Venus"}]},
        labels={"year_lord": "Year Lord (weekday lord)"},
    )
    assert md.replace("**", "").count("Year Lord (weekday lord): Venus") == 3
    assert "Year Lord:" not in md


def test_varshaphal_markdown_says_year_lord_is_the_weekday_lord() -> None:
    from tools.varshaphal import VARSHAPHAL_MARKDOWN_LABELS

    md = structured_markdown("Varshaphal (2026)", {"data": {"year_lord": "Venus", "varsha_pati": {"planet": "Mercury"}}}, labels=VARSHAPHAL_MARKDOWN_LABELS)
    assert "**Year Lord (weekday lord; the Tajika year lord is Varsha Pati)**: Venus" in md
    assert "**Varsha Pati**" in md
