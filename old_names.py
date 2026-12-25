"""Old field names the REST API still returns beside the new ones.

The API keeps an old field beside its new form, so code written against the old
name keeps working: the old names of doshas and kootas and the crystals'
``origins`` until 2027-02-01, the others with no announced end. In a chat answer
the same thing under two names reads as two things, so the readable (markdown)
answer shows the new name only. The JSON answer is the API's own and keeps both.

An old field is left out only when its new form is in the same answer and says
the same, so nothing can be lost if the API changes first. ``None`` means the
API retired the field without a replacement.
"""

from __future__ import annotations

from typing import Any

# tool -> {path of the old field in ``data``: path of the field that replaces it}.
# ``*`` stands for every key of an object or every item of a list.
OLD_FIELDS: dict[str, dict[str, str | None]] = {
    "asterwise_get_doshas": {
        "doshas.kala_sarpa": "doshas.kaal_sarp",
        "doshas.kala_amrita": "doshas.kaal_amrit",
        "doshas.paap_kartari": "doshas.papa_kartari",
    },
    "asterwise_get_compatibility": {"breakdown": "kootas"},
    "asterwise_get_dashakoot": {"breakdown": "kootas", "max_per_koota": "koota_max"},
    "asterwise_get_porutham": {"breakdown": "poruthams"},
    "asterwise_get_thirumana_porutham": {"breakdown": "poruthams"},
    "asterwise_get_lo_shu_grid": {
        "number_analysis.*.plane": "number_analysis.*.lo_shu_plane",
        "plane_analysis.golden_yod": "plane_analysis.emotional_plane",
        "plane_analysis.silver_yod": "plane_analysis.will_plane",
    },
    "asterwise_get_crystal": {"origins": None},
    "asterwise_get_crystals": {"crystals.*.origins": None},
    "asterwise_get_crystal_by_planet": {"crystals.*.origins": None},
    "asterwise_get_crystal_recommendations": {"crystals.*.origins": None},
    "asterwise_get_crystal_recommendations_natal": {"crystals.*.origins": None},
    "asterwise_get_lal_kitab_remedies": {"remedies.*.remedies.*.page": None},
    "asterwise_get_rudraksha": {"wearing_finger": None, "planets.*.wearing_finger": None},
    "asterwise_get_western_composite": {
        "aspects.*.person1_planet": "aspects.*.planet_a",
        "aspects.*.person2_planet": "aspects.*.planet_b",
        "aspects.*.person1_planet_id": "aspects.*.planet_a_id",
        "aspects.*.person2_planet_id": "aspects.*.planet_b_id",
    },
    "asterwise_get_tamil_panchanga": {"emagandam": "yamagandam"},
    # The summed-chart reductions are not classical values; the API keeps them for old code.
    "asterwise_get_ashtakavarga": {
        "after_trikona": "bhinna_after_trikona",
        "after_ekadhipatya": "sarva_reduced",
    },
}


# New fields that correct the old one or word it differently, so the two are meant to differ.
_MAY_DIFFER = frozenset({"lo_shu_plane", "emotional_plane", "will_plane", "bhinna_after_trikona", "sarva_reduced"})


def _says(value: Any) -> Any:
    """What a field says, whatever its own keys are called (``Dinam`` or ``dina``); the API sends both in one order."""
    return [repr(v) for v in value.values()] if isinstance(value, dict) else value


def _replaced(node: dict[str, Any], old: str, new: str) -> bool:
    """True when ``new`` is filled and says what ``old`` says."""
    if node.get(new) in (None, "", [], {}):
        return node.get(new) == node[old] and new in node  # both empty: the new name is enough
    return new in _MAY_DIFFER or _says(node[old]) == _says(node[new])


def _without(node: Any, parts: list[str], new_key: str | None) -> Any:
    """``node`` without the field at ``parts``, where a sibling replaces it (or nothing does)."""
    head, rest = parts[0], parts[1:]
    if isinstance(node, list):
        return [_without(item, rest, new_key) for item in node] if head == "*" and rest else node
    if not isinstance(node, dict):
        return node
    if not rest:
        if head not in node or (new_key is not None and not _replaced(node, head, new_key)):
            return node
        return {k: v for k, v in node.items() if k != head}
    return {k: _without(v, rest, new_key) if head in ("*", k) else v for k, v in node.items()}


def without_old_names(tool: str | None, payload: Any) -> Any:
    """The API answer with each renamed field shown once, under its new name.

    ``payload`` is the whole answer (``{"data": ...}``) or the data itself.
    A tool without old fields gets its answer back as it is.
    """
    paths = OLD_FIELDS.get(tool or "")
    if not paths:
        return payload
    enveloped = isinstance(payload, dict) and isinstance(payload.get("data"), dict)
    data = payload["data"] if enveloped else payload
    for old, new in paths.items():
        data = _without(data, old.split("."), new.rsplit(".", 1)[-1] if new else None)
    return {**payload, "data": data} if enveloped else data
