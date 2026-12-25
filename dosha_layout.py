"""Readable layout of the single-chart dosha answer.

The answer first says which doshas the chart has, which ones formed but are
canceled, and which are absent; then the details of each. Every value the API
sends is shown except nulls, empty lists, the fixed ids and numbers that repeat
a name, and a sentence the same dosha has already said (all of them are in the
JSON answer). An answer of an unexpected shape is shown whole in the general
layout: "none" is only ever said about doshas the API has checked.
"""

from __future__ import annotations

import re
from typing import Any

from runtime import structured_markdown

# The names used on the API reference page "Names and ids".
_NAMES = {
    "kaal_sarp": "Kaal Sarp Dosha",
    "kaal_amrit": "Kaal Amrit Yoga",
    "guru_chandal": "Guru Chandal Dosha",
}
# Field names that need more than their underscores taken out.
_FIELD_NAMES = {
    "per_house_flags": "houses hemmed",
    "portion_1based": "portion of the day or night",
    "cancelled": "canceled",
    "cancelled_by": "canceled by",
    "d9_note": "D9 note",
    "d9_present": "in the D9",
}
# Fields whose bare name would say something else to a reader.
_FIELD_NAMES_IN = {
    # The house of Mars counted from each point, not the house of the Moon or Venus.
    "mangal_dosha": {
        "mars_house": "house of Mars",
        "moon_house": "house of Mars counted from the Moon",
        "venus_house": "house of Mars counted from Venus",
        "from_moon": "in a dosha house from the Moon",
        "from_venus": "in a dosha house from Venus",
    },
    "papa_kartari": {
        "lagna": "Lagna hemmed",
        "chandra": "Moon hemmed",
        "lagna_flanks": "beside the Lagna",
        "chandra_flanks": "beside the Moon",
    },
}
# Signs the API sends as a number counted from 0 (Mesha).
_SIGN_NUMBERS = frozenset({"rahu_sign", "ketu_sign"})
_SIGNS = ("Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya", "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena")
_WEEKDAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
# Compares two charts, so the answer for one chart can only say that it was not checked.
_TWO_CHARTS = frozenset({"nadi_dosha"})
# Fields whose sentences the API may send a second time under another field of the same dosha.
_MAY_REPEAT = frozenset({"notes", "combinations", "factors"})
_UNSURE = "needs the birth time to be certain"
_PROPER = re.compile(r"\b(sun|moon|mars|mercury|jupiter|venus|saturn|rahu|ketu|lagna|sade sati)\b")
# Shown in their own place, not in the list of details.
_OWN_PLACE = frozenset({"present", "types", "needs_birth_time", "interpretation_summary", "keywords", "remedies", "details"})


def _name(key: str) -> str:
    return _NAMES.get(key) or key.replace("_", " ").title()


def _field(key: Any, dosha: str = "") -> str:
    """``from_moon`` -> ``from Moon``."""
    own = _FIELD_NAMES_IN.get(dosha, {}).get(str(key))
    if own:
        return own
    text = _FIELD_NAMES.get(str(key)) or str(key).replace("_", " ")
    return _PROPER.sub(lambda m: m.group(0).title(), text)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _is_id_twin(key: str, siblings: dict[str, Any]) -> bool:
    """True for ``planet_id`` beside ``planet``, ``type_ids`` beside ``types``: the name says the same."""
    if key == "sign_index":
        return not _is_empty(siblings.get("sign_name"))
    if key.endswith("_ids"):
        stem = key[: -len("_ids")]
        return f"{stem}s" in siblings or stem in siblings
    return key.endswith("_id") and key[: -len("_id")] in siblings


def _named(key: str, value: Any) -> Any:
    """The name for a number that stands for a sign or a weekday; any other value as it is."""
    names = _SIGNS if key in _SIGN_NUMBERS else _WEEKDAYS if key == "vedic_weekday" else ()
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(names):
        return names[value]
    return value


def _plain(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _line(value: Any) -> str:
    """One line for a value of any shape."""
    if isinstance(value, dict):
        shown = {k: v for k, v in value.items() if not _is_empty(v) and not _is_id_twin(k, value)}
        # A row of yes/no answers (houses 1-12) says more as the list of its yeses.
        if shown and all(isinstance(v, bool) for v in shown.values()) and all(str(k).isdigit() for k in shown):
            yes = [str(k) for k, v in shown.items() if v]
            return ", ".join(yes) if yes else "none"
        return "; ".join(f"{_field(k)}: {_line(v)}" for k, v in shown.items())
    if isinstance(value, list):
        inner = [_line(v) for v in value if not _is_empty(v)]
        return (" | " if any(isinstance(v, dict) for v in value) else ", ").join(x for x in inner if x)
    return _plain(value)


def _said_elsewhere(key: str, value: Any, details: dict[str, Any]) -> bool:
    """True when every sentence of a list is also in another field that says more."""
    if key not in _MAY_REPEAT or not isinstance(value, list):
        return False
    hemmed = details.get("per_house_flags")
    others = [
        *_leaves({k: v for k, v in details.items() if k not in _MAY_REPEAT}),
        *(f"H{house} hemmed" for house, yes in (hemmed.items() if isinstance(hemmed, dict) else ()) if yes),
    ]
    return all(v in others for v in value)


def _leaves(value: Any) -> list[Any]:
    if isinstance(value, dict):
        value = list(value.values())
    return [x for v in value for x in _leaves(v)] if isinstance(value, list) else [value]


def _detail_lines(name: str, block: dict[str, Any]) -> list[str]:
    details = block["details"]
    lines = []
    # The sentence that explains the finding comes first.
    if not _is_empty(details.get("description")):
        lines.append(f"- {_line(details['description'])}")
    if not _is_empty(block.get("types")):
        lines.append(f"- Type: {_line(block['types'])}")
    extra = {k: v for k, v in block.items() if k not in _OWN_PLACE}
    for source in ({k: v for k, v in details.items() if k != "description"}, extra):
        for key, value in source.items():
            if _is_empty(value) or _is_id_twin(key, {**source, **block}):
                continue
            if key == "type" and value in (block.get("types") or []):
                continue  # the Type line has said it
            text = _line(_named(key, value))
            if not text or _said_elsewhere(key, value, details):
                continue
            label = _field(key, name)
            if key == "severity" and _canceled(block):
                label = "severity before the cancellation"
            lines.append(f"- {_sentence(label)}: {text}")
    return lines


def _texts(block: dict[str, Any]) -> list[str]:
    """The summary, keywords and remedies of a dosha."""
    lines: list[str] = []
    if not _is_empty(block.get("interpretation_summary")):
        lines += ["", _line(block["interpretation_summary"])]
    if not _is_empty(block.get("keywords")):
        lines += ["", f"Keywords: {_line(block['keywords'])}"]
    if not _is_empty(block.get("remedies")):
        remedies = block["remedies"]
        lines += ["", "Traditional remedies:"]
        lines += [f"- {_line(r)}" for r in remedies] if isinstance(remedies, list) else [f"- {_line(remedies)}"]
    return lines


def _canceled(block: dict[str, Any]) -> bool:
    return not block["present"] and bool(block["details"].get("cancellations"))


def _as_expected(doshas: Any) -> bool:
    """True when every dosha says yes or no and carries its details as an object."""
    return isinstance(doshas, dict) and bool(doshas) and all(
        isinstance(b, dict) and isinstance(b.get("present"), bool) and isinstance(b.get("details", {}), dict)
        for b in doshas.values()
    )


def doshas_md(payload: dict[str, Any]) -> str:
    """Markdown for the answer of ``/v1/astro/dosha`` (old names already taken out)."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not _as_expected(data.get("doshas")):
        return structured_markdown("Doshas", payload)
    doshas = {k: {**v, "details": v.get("details") or {}} for k, v in data["doshas"].items()}
    groups: dict[str, list[str]] = {"present": [], "canceled": [], "undecided": [], "absent": [], "two charts": []}
    for key, block in doshas.items():
        if block["present"]:
            groups["present"].append(key)
        elif block.get("needs_birth_time"):
            groups["undecided"].append(key)
        elif _canceled(block):
            groups["canceled"].append(key)
        elif key in _TWO_CHARTS:
            groups["two charts"].append(key)
        else:
            groups["absent"].append(key)

    def unsure(key: str) -> str:
        return f" ({_UNSURE})" if doshas[key]["present"] and doshas[key].get("needs_birth_time") else ""

    def names(group: str) -> str:
        return ", ".join(_name(k) + unsure(k) for k in groups[group])

    lines = ["## Doshas", "", f"- **Present**: {names('present') or 'none'}"]
    if groups["canceled"]:
        lines.append(f"- **Formed, but canceled**: {names('canceled')}")
    if groups["undecided"]:
        lines.append(f"- **Cannot be decided without the birth time**: {names('undecided')}")
    if groups["absent"]:
        lines.append(f"- **Not present**: {names('absent')}")
    if groups["two charts"]:
        lines.append(f"- **Not checked, because it compares two charts**: {names('two charts')}")

    for group, state in (("present", "present"), ("canceled", "formed, but canceled"),
                         ("undecided", "cannot be decided without the birth time")):
        for key in groups[group]:
            block = doshas[key]
            lines += ["", f"### {_name(key)}: {state}{unsure(key)}", *_detail_lines(key, block), *_texts(block)]

    for group, title in (("absent", "Not present: what was checked"), ("two charts", "Not checked for one chart")):
        notes = [(key, [*_detail_lines(key, doshas[key]), *filter(None, _texts(doshas[key]))]) for key in groups[group]]
        if any(found for _, found in notes):
            lines += ["", f"### {title}"]
            for key, found in notes:
                if found:
                    lines += [f"- **{_name(key)}**", *(f"  {line}" for line in found)]

    rest = {k: v for k, v in data.items() if k != "doshas" and not _is_empty(v)}
    if data is not payload:
        # A notice the API puts beside the data; the two fields every answer has say nothing here.
        rest |= {k: v for k, v in payload.items() if k not in ("data", "success", "message") and not _is_empty(v)}
    if rest:
        lines.append("")
        lines += [f"- {_sentence(_field(k))}: {_line(v)}" for k, v in rest.items()]
    return "\n".join(lines)
