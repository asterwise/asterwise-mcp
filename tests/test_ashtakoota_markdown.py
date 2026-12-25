"""The Ashtakoota markdown shows each Rajju/Vedha state the API can return."""

import json
import re
from pathlib import Path

import pytest

from runtime import without_ids_and_nulls
from tools.matchmaking import _ashtakoota_md, _in_words


def _data(rajju: dict, vedha: dict, exception: str | None = None) -> dict:
    return {
        "total_score": 15.5,
        "classical_vetoes": {
            "has_veto": bool(rajju.get("counted") or vedha.get("counted")),
            "rajju": {"description": "Rajju text.", **rajju},
            "vedha": {"description": "Vedha text.", **vedha},
            "exception": exception,
            "veto_note": "Note.",
        },
    }


def test_counted_rajju_is_shown_as_counted():
    md = _ashtakoota_md(_data({"present": True, "counted": True}, {"present": False, "counted": False}))
    assert "**Rajju**: counted against the match. Rajju text." in md
    assert "**Vedha**: not present. Vedha text." in md


def test_present_but_lifted_rajju_names_the_exception():
    md = _ashtakoota_md(
        _data({"present": True, "counted": False}, {"present": True, "counted": False}, "same_sign_lord")
    )
    assert "**Rajju**: present, not counted (sign-lord exception)." in md
    assert "**Vedha**: present, not counted (sign-lord exception)." in md
    assert "counted against the match" not in md.split("All details")[0]


def test_absent_checks_and_missing_block():
    md = _ashtakoota_md(_data({"present": False, "counted": False}, {"present": False, "counted": False}))
    assert "**Rajju**: not present." in md
    md2 = _ashtakoota_md({"total_score": 20})
    assert "**Rajju**" not in md2 and "**Vedha**" not in md2
    assert "never change it" in md2


def test_the_states_are_shown_for_the_whole_api_answer_too():
    """The API sends the answer inside ``data``."""
    data = _data({"present": True, "counted": True}, {"present": False, "counted": False})
    md = _ashtakoota_md({"success": True, "message": "success", "data": data})
    assert "**Rajju**: counted against the match. Rajju text." in md
    assert "**Vedha**: not present. Vedha text." in md


def test_the_score_comes_first():
    md = _ashtakoota_md({"success": True, "data": {**_data({}, {}), "compatibility_level": "Ordinary"}})
    assert md.startswith("## Ashtakoota (Guna Milan)\n\n- **Score**: 15.5 of 36 (Ordinary)\n\nRajju and Vedha are")
    assert "**Score**: 20 of 36\n" in _ashtakoota_md({"total_score": 20})
    assert "**Score**" not in _ashtakoota_md({"total_score": None}) + _ashtakoota_md({"message": "x"})


def test_an_exception_is_said_in_words():
    answer = {"rasi": {"passed": True, "exception": "friendly_sign_lords"}, "rows": [{"exception": "a_new_code"}, {"exception": None}]}
    assert _in_words(answer) == {"rasi": {"passed": True, "exception": "the lords of the two Moon signs are friends"},
                                 "rows": [{"exception": "a_new_code"}, {"exception": None}]}
    md = _ashtakoota_md(_data({"present": True, "counted": False}, {}, "same_sign_lord"))
    assert "**Exception**: both Moon signs have the same lord" in md and "same_sign_lord" not in md


@pytest.mark.parametrize("vetoes", [None, [], ["Rajju"], "none", 3, True])
def test_checks_of_an_unexpected_shape_do_not_stop_the_answer(vetoes):
    md = _ashtakoota_md({"data": {"total_score": 20, "classical_vetoes": vetoes}})
    assert "**Score**: 20 of 36" in md and "**Rajju**:" not in md
    assert not vetoes or str(vetoes[0] if isinstance(vetoes, list) else "Yes" if vetoes is True else vetoes) in md.split("## All details")[1]


@pytest.mark.parametrize("field,value,words", [
    ("match_status", "none_manglik", "neither partner is Manglik"),
    ("match_status", "a_new_code", "a_new_code"),
    ("other", "mismatch", "mismatch"),
    ("description", "Nadi Porutham absent — same Nadi (Nadi Dosha, #99).", "Nadi Porutham absent — same Nadi (Nadi Dosha)."),
    ("description", "Varna Porutham present — groom Varna ≥ bride (#92).", "Varna Porutham present — groom Varna ≥ bride."),
    ("person_a_cancellations", ["House-specific sign exception (#79 cond 4)"], ["Mars is in a sign that is an exception for its house from the Lagna"]),
    ("person_a_cancellations", [], "none"), ("dosha_cancellations", {}, "none"),
    ("count", 0, 0), ("passed", False, False), ("exception", None, None),
])
def test_codes_and_rule_numbers_are_said_in_words(field, value, words):
    assert _in_words({field: value}) == {field: words}


def test_a_veto_among_the_concerns_is_a_line_like_the_others():
    veto = {"veto_type": "Rajju", "severity": "critical", "description": "Rajju Dosha (Kati, waist group).", "body_part": "Kati"}
    said = _in_words({"concerns": ["Low Varna score.", veto, {"another": "shape"}]})["concerns"]
    assert said == ["Low Varna score.", "Rajju, counted against the match (severity: critical): Rajju Dosha (Kati, waist group).", {"another": "shape"}]


@pytest.mark.parametrize("tool", ["compatibility", "dashakoot", "porutham", "thirumana_porutham"])
def test_no_code_of_the_api_is_left_in_a_matching_answer(tool):
    answers = Path(__file__).parent / "fixtures" / "api_answers"
    for path in answers.glob(f"asterwise_get_{tool}.json"):
        text = json.dumps(_in_words(without_ids_and_nulls(json.loads(path.read_text(encoding="utf-8")))), ensure_ascii=False)
        assert "#" not in text and not re.findall(r': "[a-z]+(?:_[a-z]+)+"', text)
