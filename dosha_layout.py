"""Readable layout of the single-chart dosha answer.

The answer first says which doshas the chart has, which ones formed but are
canceled, and which are absent; then the details of each. Every value the API
sends is shown except nulls, empty lists and the fixed ids that repeat a name
(all of them are in the JSON answer).
"""

from __future__ import annotations

import re
from typing import Any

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
_PROPER = re.compile(r"\b(sun|moon|mars|mercury|jupiter|venus|saturn|rahu|ketu|lagna|sade sati)\b")
# Shown in their own place, not in the list of details.
_OWN_PLACE = frozenset({"present", "types", "needs_birth_time", "interpretation_summary", "keywords", "remedies", "details"})


def _name(key: str) -> str:
    return _NAMES.get(key) or key.replace("_", " ").title()


def _field(key: Any) -> str:
    """``from_moon`` -> ``from Moon``."""
    text = _FIELD_NAMES.get(str(key)) or str(key).replace("_", " ")
    return _PROPER.sub(lambda m: m.group(0).title(), text)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _is_id_twin(key: str, siblings: dict[str, Any]) -> bool:
    """True for ``planet_id`` beside ``planet``, ``type_ids`` beside ``types``: the name says the same."""
    if key.endswith("_ids"):
        stem = key[: -len("_ids")]
        return f"{stem}s" in siblings or stem in siblings
    return key.endswith("_id") and key[: -len("_id")] in siblings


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


def _detail_lines(block: dict[str, Any]) -> list[str]:
    details = block.get("details") if isinstance(block.get("details"), dict) else {}
    lines = []
    # The sentence that explains the finding comes first.
    if not _is_empty(details.get("description")):
        lines.append(f"- {details['description']}")
    if not _is_empty(block.get("types")):
        lines.append(f"- Type: {_line(block['types'])}")
    extra = {k: v for k, v in block.items() if k not in _OWN_PLACE}
    for source in ({k: v for k, v in details.items() if k != "description"}, extra):
        for key, value in source.items():
            if _is_empty(value) or _is_id_twin(key, {**source, **block}):
                continue
            text = _line(value)
            if text:
                lines.append(f"- {_sentence(_field(key))}: {text}")
    return lines


def _canceled(block: dict[str, Any]) -> bool:
    details = block.get("details")
    return not block.get("present") and isinstance(details, dict) and bool(details.get("cancellations"))


def doshas_md(payload: dict[str, Any]) -> str:
    """Markdown for the answer of ``/v1/astro/dosha`` (old names already taken out)."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    doshas = {k: v for k, v in (data.get("doshas") or {}).items() if isinstance(v, dict)}
    groups: dict[str, list[str]] = {"present": [], "canceled": [], "undecided": [], "absent": []}
    for key, block in doshas.items():
        if block.get("present"):
            groups["present"].append(key)
        elif block.get("needs_birth_time"):
            groups["undecided"].append(key)
        elif _canceled(block):
            groups["canceled"].append(key)
        else:
            groups["absent"].append(key)

    def names(group: str) -> str:
        return ", ".join(
            _name(k) + (" (needs the birth time to be certain)" if group == "present" and doshas[k].get("needs_birth_time") else "")
            for k in groups[group]
        )

    lines = ["## Doshas", "", f"- **Present**: {names('present') or 'none'}"]
    if groups["canceled"]:
        lines.append(f"- **Formed, but canceled**: {names('canceled')}")
    if groups["undecided"]:
        lines.append(f"- **Cannot be decided without the birth time**: {names('undecided')}")
    if groups["absent"]:
        lines.append(f"- **Not present**: {names('absent')}")

    for group, state in (("present", "present"), ("canceled", "formed, but canceled"),
                         ("undecided", "needs the birth time")):
        for key in groups[group]:
            block = doshas[key]
            lines += ["", f"### {_name(key)}: {state}", *_detail_lines(block)]
            if not _is_empty(block.get("interpretation_summary")):
                lines += ["", str(block["interpretation_summary"])]
            if not _is_empty(block.get("keywords")):
                lines += ["", f"Keywords: {_line(block['keywords'])}"]
            if not _is_empty(block.get("remedies")):
                remedies = block["remedies"]
                lines += ["", "Traditional remedies:"]
                lines += [f"- {_line(r)}" for r in remedies] if isinstance(remedies, list) else [f"- {_line(remedies)}"]

    notes = [(key, _detail_lines(doshas[key])) for key in groups["absent"]]
    if any(found for _, found in notes):
        lines += ["", "### Not present: what was checked"]
        for key, found in notes:
            if found:
                lines += [f"- **{_name(key)}**", *(f"  {line}" for line in found)]

    rest = {k: v for k, v in data.items() if k != "doshas" and not _is_empty(v)}
    if rest:
        lines.append("")
        lines += [f"- {_sentence(_field(k))}: {_line(v)}" for k, v in rest.items()]
    return "\n".join(lines)
