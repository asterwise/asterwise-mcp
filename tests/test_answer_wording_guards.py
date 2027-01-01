"""Guards for the readable dosha, matching and Lo Shu answers: mistakes here would change what a reader is told."""

import json
from pathlib import Path

import pytest

from dosha_layout import doshas_md
from old_names import OLD_FIELDS
from tests.test_old_names import DECLARED
from tools.matchmaking import _CODES, _LABELS
from tools.numerology import _readable_grid

FIXTURES = Path(__file__).parent / "fixtures" / "api_answers"
HOUSE = "House-specific sign exception (#79 cond 4)"
YOGAKARAKA = "Ascendant-specific cancellation (Yogakaraka Lagna)"


def test_the_table_of_old_fields_is_exactly_what_the_api_declares():
    """One path too many would take a field that is still needed, such as a safety caution, out of an answer."""
    assert {tool: set(fields) for tool, fields in OLD_FIELDS.items()} == DECLARED


@pytest.mark.parametrize("reason", [HOUSE, YOGAKARAKA])
def test_a_reason_of_the_lagna_is_never_said_to_hold_whatever_the_lagna_is(reason):
    row = {"ref": "Lagna", "ref_id": "lagna", "mars_house": 2, "severity": "lower", "cancelled": True, "cancelled_by": [reason]}
    details = {
        "mars_house": 2, "moon_house": 9, "venus_house": 12, "per_reference": [row], "cancellations": [reason],
        "severity": "lower", "retrograde_potency": False, "description": "Mars in a Mangal Dosha house.",
    }
    dosha = {"present": False, "types": [], "details": details, "needs_birth_time": True}
    md = doshas_md({"data": {"doshas": {"mangal_dosha": dosha}, "birth_time_provided": False}})
    assert "Mangal Dosha" in md and "Whatever the Lagna is" not in md


def test_the_manglik_result_of_a_match_is_put_into_the_right_words():
    assert _CODES["match_status"] == {
        "none_manglik": "neither partner is Manglik",
        "both_manglik_balanced": "both partners are Manglik, at the same level",
        "both_manglik_unequal": "both partners are Manglik, at different levels",
        "mismatch": "one partner is Manglik and the other is not",
        "not_checked": "not checked, because it needs the birth details of both people",
    }
    assert _CODES["exception"]["opposite_signs"] == "the two Moon signs are opposite each other"
    assert _LABELS["hard_veto"] == "Ruled Out By Rajju Or Vedha"


def test_only_the_grid_of_a_lo_shu_answer_changes():
    answer = json.loads((FIXTURES / "asterwise_get_lo_shu_grid.json").read_text(encoding="utf-8"))
    shown = _readable_grid(answer)["data"]
    kept = {k: v for k, v in answer["data"].items() if k != "grid"}
    assert {k: v for k, v in shown.items() if not k.startswith("grid")} == kept
