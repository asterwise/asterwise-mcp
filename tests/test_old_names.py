"""A field the API returns under an old and a new name is shown once in a chat answer.

Found 2026-12-25: a kundli made in a chat listed Kaal Sarp and Kala Sarpa as two
doshas. The API returns three renamed doshas, and the old fields of fourteen more
tools, beside the new ones so that code keeps working (some until 2027-02-01); a reader
sees each as a second item. The answers in tests/fixtures/api_answers are real
answers of the API code for made-up births.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

import runtime
from dosha_layout import doshas_md
from models import ResponseFormat
from old_names import _MAY_DIFFER, OLD_FIELDS, without_old_names
from runtime import format_tool_result, structured_markdown, tool_guard, without_ids_and_nulls

FIXTURES = Path(__file__).parent / "fixtures" / "api_answers"
# Fields the API's own spec marks deprecated or legacy, by the tool that shows them
# (read from https://api.asterwise.com/openapi.json on 2026-12-25).
# Not here: `page` of the Lal Kitab remedies. Their own layout never shows it.
DECLARED = {
    "asterwise_get_compatibility": {"breakdown"},
    "asterwise_get_dashakoot": {"breakdown", "max_per_koota"},
    "asterwise_get_porutham": {"breakdown"},
    "asterwise_get_thirumana_porutham": {"breakdown"},
    "asterwise_get_doshas": {"doshas.kala_sarpa", "doshas.kala_amrita", "doshas.paap_kartari"},
    "asterwise_get_lo_shu_grid": {"number_analysis.*.plane", "plane_analysis.golden_yod", "plane_analysis.silver_yod"},
    "asterwise_get_crystals": {"crystals.*.origins"},
    "asterwise_get_crystal": {"origins"},
    "asterwise_get_crystal_by_planet": {"crystals.*.origins"},
    "asterwise_get_crystal_recommendations": {"crystals.*.origins"},
    "asterwise_get_crystal_recommendations_natal": {"crystals.*.origins"},
    "asterwise_get_rudraksha": {"wearing_finger", "planets.*.wearing_finger"},
    "asterwise_get_ashtakavarga": {"after_trikona", "after_ekadhipatya"},
    "asterwise_get_western_composite": {
        "aspects.*.person1_planet", "aspects.*.person2_planet", "aspects.*.person1_planet_id", "aspects.*.person2_planet_id",
    },
    "asterwise_get_tamil_panchanga": {"emagandam"},
}


def _answer(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _values(node: Any, parts: list[str]) -> list[Any]:
    """Every value found at a dotted path; ``*`` is any key or item."""
    if not parts:
        return [node]
    head, rest = parts[0], parts[1:]
    if isinstance(node, list):
        return [v for item in node for v in _values(item, rest)] if head == "*" else []
    if not isinstance(node, dict):
        return []
    return [v for k, item in node.items() if head in ("*", k) for v in _values(item, rest)]


def _show(tool: str, answer: dict[str, Any], response_format: ResponseFormat = ResponseFormat.MARKDOWN) -> str:
    async def run() -> str:
        async with tool_guard(tool):
            return format_tool_result(answer, response_format, lambda d: structured_markdown("T", d))

    return asyncio.run(run())


FILES = sorted(p.stem for p in FIXTURES.glob("*.json"))


def test_every_field_the_api_calls_old_is_in_the_table():
    for tool, fields in DECLARED.items():
        assert fields <= set(OLD_FIELDS[tool]), tool


def test_every_tool_in_the_table_exists_and_runs_under_its_own_name():
    source = "\n".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parents[1] / "tools").glob("*.py"))
    for tool in OLD_FIELDS:
        assert f'name="{tool}"' in source and f'tool_guard("{tool}")' in source, tool


@pytest.mark.parametrize("name", FILES)
def test_old_and_new_field_hold_the_same_and_only_the_old_one_goes(name: str):
    tool, answer = name.split(".")[0], _answer(name)
    before = json.dumps(answer, sort_keys=True)
    after = without_old_names(tool, answer)
    assert json.dumps(answer, sort_keys=True) == before  # the API answer itself is not touched
    seen = 0
    for old, new in OLD_FIELDS[tool].items():
        old_values = _values(answer["data"], old.split("."))
        seen += len(old_values)
        assert _values(after["data"], old.split(".")) == [], old
        if new:
            new_values = _values(answer["data"], new.split("."))
            assert len(new_values) >= len(old_values), new
            assert _values(after["data"], new.split(".")) == new_values, new
    assert seen, f"{name} has none of the old fields: the test proves nothing"

    def leaves(node: Any, path: tuple = ()) -> set:
        if isinstance(node, dict):
            return {x for k, v in node.items() for x in leaves(v, (*path, k))} or {path}
        if isinstance(node, list):
            return {x for i, v in enumerate(node) for x in leaves(v, (*path, i))} or {path}
        return {path}

    gone = leaves(answer["data"]) - leaves(after["data"])
    old_paths = [old.split(".") for old in OLD_FIELDS[tool]]
    for path in gone:  # nothing left the answer but the old fields and what is inside them
        assert any(
            len(path) >= len(o) and all(a in ("*", str(b)) for a, b in zip(o, path)) for o in old_paths
        ), path


@pytest.mark.parametrize("name", ["asterwise_get_doshas.present_pairs"])
def test_renamed_doshas_say_the_same_under_both_names(name: str):
    doshas = _answer(name)["data"]["doshas"]
    for old, new in OLD_FIELDS["asterwise_get_doshas"].items():
        assert doshas[old.split(".")[1]] == doshas[new.split(".")[1]]


@pytest.mark.parametrize("name", FILES)
def test_json_is_the_api_answer_with_both_names(name: str):
    """Programs read the JSON; the API keeps both names, the renamed doshas and kootas until 2027-02-01."""
    tool, answer = name.split(".")[0], _answer(name)
    shown = json.loads(_show(tool, answer, ResponseFormat.JSON))
    for old in OLD_FIELDS[tool]:
        assert len(_values(shown["data"], old.split("."))) == len(_values(answer["data"], old.split(".")))


def test_an_old_field_stays_when_its_new_form_is_missing():
    assert without_old_names("asterwise_get_porutham", {"data": {"breakdown": {"Dinam": 1}}}) == {"data": {"breakdown": {"Dinam": 1}}}
    assert without_old_names("asterwise_get_porutham", {"breakdown": 1, "poruthams": 1}) == {"poruthams": 1}
    assert without_old_names("asterwise_get_yogas", {"breakdown": 1}) == {"breakdown": 1}
    assert without_old_names(None, [1]) == [1]
    # After 2027-02-01 the API sends only the new names: nothing to do.
    assert without_old_names("asterwise_get_doshas", {"data": {"doshas": {"kaal_sarp": {}}}}) == {"data": {"doshas": {"kaal_sarp": {}}}}


@pytest.mark.parametrize("new", [None, {}, {"dina": 0}, {"dina": 1, "gana": 1}])
def test_an_old_field_stays_when_the_new_one_is_empty_or_says_something_else(new: Any):
    answer = {"data": {"breakdown": {"Dinam": 1}, "poruthams": new}}
    assert without_old_names("asterwise_get_porutham", answer) == answer


def test_empty_under_both_names_is_shown_once():
    assert without_old_names("asterwise_get_porutham", {"breakdown": {}, "poruthams": {}}) == {"poruthams": {}}


@pytest.mark.parametrize("name", FILES)
def test_the_two_names_say_the_same_unless_the_table_allows_a_difference(name: str):
    """Whether the pair may be shown once: compared here on real answers, without the code under test."""
    tool, data = name.split(".")[0], _answer(name)["data"]
    for old, new in OLD_FIELDS[tool].items():
        if new and new.rsplit(".", 1)[-1] not in _MAY_DIFFER:
            pairs = list(zip(_values(data, old.split(".")), _values(data, new.split(".")), strict=True))
            for a, b in pairs:
                a, b = (sorted(map(str, x.values())) if isinstance(x, dict) else x for x in (a, b))
                assert a == b, (old, new)


def test_the_new_name_is_never_a_pointer_to_the_old_copy():
    """Long repeats become "(identical to ...)"; the copy that stays must be the new one."""
    long_text = "A long sentence about one porutham, the same under both names. " * 8
    answer = {"data": {"breakdown": {"Dinam": {"description": long_text}}, "poruthams": {"dina": {"description": long_text}}}}
    shown = _show("asterwise_get_porutham", answer)
    assert "identical to" not in shown and shown.count(long_text.strip()) == 1


def test_the_rule_follows_the_running_tool_only():
    both = {"data": {"breakdown": 1, "poruthams": 1}}

    async def run(tool: str) -> str:
        async with tool_guard(tool):
            await asyncio.sleep(0)  # let the other tool start in between
            return format_tool_result(both, ResponseFormat.MARKDOWN, lambda d: structured_markdown("T", d))

    async def together() -> list[str]:
        return await asyncio.gather(run("asterwise_get_porutham"), run("asterwise_get_yogas"))

    porutham, yogas = asyncio.run(together())
    assert "Breakdown" not in porutham and "Breakdown" in yogas

    async def fails() -> None:
        async with tool_guard("asterwise_get_porutham"):
            raise RuntimeError("x")

    async def after_an_error() -> str | None:
        with pytest.raises(Exception):
            await fails()
        return runtime._current_tool.get()

    assert asyncio.run(after_an_error()) is None


# --- the dosha answer itself ---------------------------------------------------------------


def _doshas(name: str) -> tuple[dict[str, Any], str]:
    answer = without_old_names("asterwise_get_doshas", _answer(name))
    return answer["data"]["doshas"], doshas_md(answer)


@pytest.mark.parametrize("name", [f for f in FILES if f.startswith("asterwise_get_doshas")])
def test_each_dosha_is_listed_once_and_nothing_is_empty(name: str):
    doshas, md = _doshas(name)
    head = "\n".join(x for x in md.split("\n###")[0].split("\n") if x.startswith("- **"))
    for key in doshas:
        label = {"kaal_sarp": "Kaal Sarp Dosha", "kaal_amrit": "Kaal Amrit Yoga", "guru_chandal": "Guru Chandal Dosha"}.get(
            key, key.replace("_", " ").title())
        assert head.count(label) == 1, label
        assert md.count(f"### {label}:") <= 1
    assert len(doshas) == 13
    for noise in ("Kala Sarpa", "Kala Amrita", "Paap Kartari", "null", "(empty)", "None", "{", " Ids", " ids:"):
        assert noise not in md, noise


# The API's short reasons are shown in words that need no rulebook beside them.
PLAIN = {
    "Ascendant-specific cancellation (Yogakaraka Lagna)":
        "the Lagna is Karka or Simha, for which Mars is a yogakaraka (a very helpful planet)",
    "House-specific sign exception (#79 cond 4)": "Mars is in a sign that is an exception for its house from the Lagna",
    "Ascendant-specific reduction (Mars as Lagna lord): severity lowered one tier (#79 cond 5)":
        "Mars rules the Lagna, so the severity is one step lower",
    "deep_gandanta": "deep gandanta",
}


def _in_words(text: str) -> str:
    for code, words in PLAIN.items():
        text = text.replace(code, words)
    return text


@pytest.mark.parametrize("name", [f for f in FILES if f.startswith("asterwise_get_doshas")])
def test_no_statement_of_the_answer_is_lost(name: str):
    doshas, md = _doshas(name)
    for key, block in doshas.items():
        if block["present"]:
            assert _in_words(block["interpretation_summary"]) in md
            assert all(remedy in md for remedy in block["remedies"] or [])
            assert all(word in md for word in block["keywords"] or [])
        details = block["details"]
        for text in [details.get("description"), (details.get("note") or "").replace("/v1/astro/matchmaking", "asterwise_get_compatibility"), *(details.get("cancellations") or []),
                     *(details.get("indicators") or []), *(n for n in details.get("notes") or [] if not n.endswith(" hemmed"))]:
            assert not text or _in_words(text).lower() in md.lower(), (key, text)
        # "Guru Chandal (with Rahu)" is said as "Jupiter in the same sign as Rahu — Guru Chandal."
        assert all(kind in md for kind in block["types"] or [] if key != "guru_chandal")


def test_present_canceled_and_undecided_are_told_apart():
    _, md = _doshas("asterwise_get_doshas")
    assert "- **Present**: Shani Dosha, Shrapit Dosha\n" in md
    assert "- **Formed, but canceled**: Mangal Dosha, Kemadruma Dosha\n" in md
    assert "### Mangal Dosha: formed, but canceled" in md
    _, md = _doshas("asterwise_get_doshas.no_birth_time")
    assert "Gulika" not in md.split("\n- **Not decided")[0]
    undecided = md.split("- **Not decided without the birth time**: ")[1].split("\n")[0]
    assert "Shani Dosha" in undecided and "Gulika" in undecided
    # Jupiter cancels Mangal Dosha here whatever the birth time is.
    assert "- **Formed, but canceled**: Mangal Dosha\n" in md and "Mangal Dosha" not in undecided


def test_a_chart_without_doshas_and_unknown_new_fields():
    assert "- **Present**: none" in doshas_md({"data": {"doshas": {"mangal_dosha": {"present": False, "details": {}}}}})
    md = doshas_md({"data": {"doshas": {"new_dosha": {"present": True, "details": {"some_fact": 1.5}, "new_field": ["a", "b"]}},
                             "birth_time_provided": True}})
    assert "### New Dosha: present" in md and "- Some fact: 1.5" in md and "- New field: a, b" in md
    assert "Birth time provided" not in md  # nothing was missing, so there is nothing to say
    odd = doshas_md({"data": {"doshas": {"gulika": {"present": True, "details": {"house": 1}, "needs_birth_time": True}},
                              "birth_time_provided": True}})
    assert "- Birth time provided: yes" in odd  # the two fields disagree: show what the API sent


def test_ids_beside_their_name_and_nulls_are_left_out_and_nothing_else():
    data = {"lord": "Sun", "lord_id": "sun", "types": ["A"], "type_ids": ["a"], "veto": None, "code_id": "x",
            "none_missing": [], "zero": 0, "no": False, "tara": None, "tara_id": "pratyak", "rows": [{"rajju": "Pada", "rajju_id": "pada"}]}
    before = copy.deepcopy(data)
    assert without_ids_and_nulls(data) == {"lord": "Sun", "types": ["A"], "code_id": "x", "none_missing": [], "zero": 0, "no": False,
                                           "tara_id": "pratyak", "rows": [{"rajju": "Pada"}]}
    assert data == before


def test_the_same_numbers_under_other_kootas_are_not_the_same_answer():
    data = {"data": {"breakdown": {"Varna": 1, "Vashya": 0}, "kootas": {"varna": 0, "vashya": 1}}}
    assert without_old_names("asterwise_get_compatibility", data) == data
    data["data"]["kootas"] = {"varna": 1, "vashya": 0}
    assert without_old_names("asterwise_get_compatibility", data) == {"data": {"kootas": {"varna": 1, "vashya": 0}}}
