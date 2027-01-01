"""The readings of a birth chart and of the day's transits, laid out to be read.

What a person asks for comes first: how the day looks, then each planet with its
outlook, its text and the reasons for it. The numbers behind the readings follow
in one table. Only what another line already says is left out; a field that is
new here is shown in that table, and an answer of an unexpected shape is shown
whole in the general layout. The JSON answer keeps every field.
"""

from __future__ import annotations

from typing import Any

from readable import _with_english, cut, label_for, readable
from runtime import structured_markdown, without_ids_and_nulls

_TRANSIT_LABELS = {
    "quality": "Verdict By House And Points", "house_rule_quality": "Verdict By House Alone",
    "bindu_override": "Points Count In The Verdict",
}
_HOUSE_LABELS = {"nature": "House By The Old Texts"}


def _text(value: Any) -> str:
    """A sentence, or a list of sentences or words, as one line; empty when there is nothing to say."""
    if isinstance(value, list):
        words = [cut(v).strip() for v in value if v not in (None, "")]
        return (" " if words and words[0].endswith(".") else ", ").join(words)
    return "" if value is None else cut(value).replace("\n", " ").strip()


def _planets(rows: Any) -> bool:
    return isinstance(rows, list) and bool(rows) and all(isinstance(r, dict) and isinstance(r.get("planet"), str) for r in rows)


class _Row:
    """One planet; what has been said about it is not shown again below."""

    def __init__(self, row: dict[str, Any]) -> None:
        self.row, self.told = row, set()

    def take(self, key: str) -> str:
        value = self.row.get(key)
        if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value)):
            return ""  # not a text: it stays with the rest
        self.told.add(key)
        return _text(value)

    def line(self, label: str, key: str) -> list[str]:
        text = self.take(key)
        return [f"- {label}: {text}"] if text else []

    def rest(self) -> dict[str, Any]:
        return {k: v for k, v in self.row.items() if k not in self.told and v not in (None, [], {})}


def _reasons(planet: _Row) -> list[str]:
    return [*planet.line("Helped by", "helped_by"), *planet.line("Held back by", "held_back_by")]


def _heading(planet: _Row, outlook: str, *more: str) -> str:
    name = planet.row["planet"]
    return ", ".join([f"**{name}: {outlook}**" if outlook else f"**{name}**", *filter(None, more)])


def _same_verdict(row: dict[str, Any]) -> bool:
    alone = row.get("is_favorable_from_moon")
    return alone is None or isinstance(alone, bool) and row.get("quality") == ("favorable" if alone else "unfavorable")


def gochar_md(payload: dict[str, Any]) -> str:
    """Markdown for the answer of ``/v1/astro/gochar``."""
    data = payload["data"] if isinstance(payload.get("data"), dict) else payload
    summary = data.get("summary")
    if not _planets(data.get("transits")) or not isinstance(summary, dict):
        return structured_markdown("Gochar (transits)", payload)
    planets = [_Row(r) for r in data["transits"]]
    day = _text(data.get("target_date"))
    lines = [f"## Gochar (transits){f' on {day}' if day else ''}", ""]
    if overview := _text(summary.get("overview")):
        lines += [overview, ""]
    beside = {} if data is payload else {k: v for k, v in payload.items() if k != "data" and (k, v) not in (("success", True), ("message", "success"))}
    above = {k: v for k, v in data.items() if k not in ("transits", "summary", "target_date") and not (k == "birth_time_provided" and v is True)}
    lines.append(readable({**beside, **above, **{k: v for k, v in summary.items() if k != "overview"}}))
    lines += ["", "### Planet by planet"]
    if any(p.row.get("transit_outlook") for p in planets):
        lines += ["", "The word after each planet is its outlook for this chart: good, mixed, or effort (it asks for patience)."]
    # Another verdict of the same kind is a column only when it differs for some planet: then it is told for every planet.
    same_for_all = set()
    if all(p.row.get("house_rule_quality") == p.row.get("quality") for p in planets):
        same_for_all.add("house_rule_quality")
    if all(_same_verdict(p.row) for p in planets):
        same_for_all.add("is_favorable_from_moon")
    for p in planets:
        until, back = p.take("sign_until"), p.take("sign_returns_on")
        lines += [
            "",
            _heading(p, p.take("transit_outlook"), until and f"in this sign until {until}", back and f"back in it on {back}"),
            *filter(None, [p.take("interpretation")]),
            *_reasons(p),
            *p.line("Themes", "themes"),
            *p.line("Classical view of this house", "house_rule_interpretation"),
            *p.line("What decides the verdict", "favorable_reason"),
        ]
        row = p.row
        p.told |= same_for_all | ({"house_rule_themes"} if row.get("house_rule_themes") == row.get("themes") else set())
    lines += ["", readable({"positions_and_rules": [p.rest() for p in planets]}, _TRANSIT_LABELS)]
    return "\n".join(lines)


def _as_ruler(block: Any) -> list[str] | None:
    """What a planet does as the ruler of a house, or None for a block of another shape."""
    known = {"lord_house", "placed_in_house", "functional_role", "functional_category", "nature", "placement_outlook", "classical", "modern"}
    if not isinstance(block, dict) or not block.get("lord_house") or set(block) - known:
        return None
    role, _, remark = _text(block.get("functional_role")).split(": ", 1)[-1].partition(". ")
    kind = _text(block.get("functional_category")).replace("_", " ")
    about = "; ".join(filter(None, [role.rstrip("."), kind]))
    outlook = _text(block.get("placement_outlook"))
    lines = [f"- As ruler of house {block['lord_house']}{f' ({about})' if about else ''}{f', {outlook}' if outlook else ''}: {' '.join(filter(None, [remark, _text(block.get('modern'))]))}".rstrip()]
    if old := _text(block.get("classical")):
        nature = _text(block.get("nature")).replace("_", " ")
        lines.append(f"  - Classical view{f' ({nature})' if nature else ''}: {old}")
    return lines


def planet_readings_md(entries: list[dict[str, Any]]) -> str:
    """The reading of every planet in its house, then the facts behind them in one table."""
    planets = [_Row(e) for e in entries]
    lines = ["### Planet by planet"]
    if any(p.row.get("placement_outlook") for p in planets):
        lines += ["", "The word after each planet is its outlook for this chart: good, mixed, or effort (it asks for patience)."]
    for p in planets:
        house = _text(p.row.get("house"))
        lines += ["", _heading(p, p.take("placement_outlook"), house and f"house {house}"), *filter(None, [p.take("modern_text")]), *_reasons(p)]
        ruled = p.row.get("bhavesh_phala")
        told = [_as_ruler(block) for block in ruled] if isinstance(ruled, list) else [None]
        if None not in told:
            p.told.add("bhavesh_phala")
            lines += [line for block in told for line in block or ()]
        lines += p.line("Classical view of this house", "classical_text")
        notes = " ".join(filter(None, (p.take(k) for k in ("dignity_note", "strength_note", "retrograde_note", "combust_note"))))
        lines += [f"- Strength: {notes}"] if notes else []
    lines += ["", readable({"facts_behind_the_readings": [without_ids_and_nulls(p.rest()) for p in planets]}, _HOUSE_LABELS)]
    return "\n".join(lines)


def natal_reading_md(data: dict[str, Any]) -> str | None:
    """A birth chart asked for with its reading: the reading first, then the chart. None without a reading."""
    answer = data["data"] if isinstance(data.get("data"), dict) else data
    if not _planets(answer.get("interpretation")):
        return None
    texts = ("ascendant_sign_interpretation", "moon_sign_interpretation", "moon_nakshatra_interpretation")
    names = {"ascendant_sign": "Rising sign", "moon_sign": "Moon sign", "moon_nakshatra": "Moon nakshatra"}
    short = [f"{label}: {_with_english(k, answer[k], answer)}" for k, label in names.items() if isinstance(answer.get(k), str)]
    # Without a birth time the houses and the rising sign are those of another hour: said first.
    note = _text(answer.get("interpretation_note")) if answer.get("birth_time_provided") is False else ""
    chart = {k: v for k, v in answer.items() if k not in (*texts, "interpretation") and not (note and k == "interpretation_note")}
    reading = {k: answer[k] for k in texts if answer.get(k)}
    parts = ["## Natal chart", note, "; ".join(short), planet_readings_md(answer["interpretation"])]
    if reading:
        parts += ["### Rising sign, Moon sign and nakshatra", readable(reading, {k: label_for(k.removesuffix("_interpretation")) for k in texts})]
    parts += ["### The chart", readable({**data, "data": chart} if answer is not data else chart)]
    return "\n\n".join(filter(None, parts))
