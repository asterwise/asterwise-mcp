"""The Ashtakoota markdown shows each Rajju/Vedha state the API can return."""

from tools.matchmaking import _ashtakoota_md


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
    assert "counted against the match" not in md.split("Full compatibility payload")[0]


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
