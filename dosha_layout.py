"""Readable layout of the single-chart dosha answer.

The answer first says which doshas the chart has, which ones formed but are
canceled, and which are absent; then the details of each. The API sends its
facts as fields for programs (``moon_house: 8``, ``per_house_flags``), and a
field name read aloud can say something untrue ("house of the Moon" for the
house of Mars counted from the Moon). So each dosha has a teller below that
puts its known fields into sentences and marks them as told.

Nothing is lost: a field no teller knows, or one whose value has a shape the
teller does not expect, is shown under its own name. Only nulls, empty lists,
the fixed ids, what the same dosha has already said and three constants (the
weight 1 of a Pitru combination, "no aspect variant" of Guru Chandal, the name
of the counting method) are left out; all of them are in the JSON answer. An answer of an unexpected shape is shown whole
in the general layout: "none" is only ever said about doshas the API has checked.

Without a birth time the API works with sunrise. Every line that depends on
the Lagna or on the place of the Moon then says so, in the lists at the top
too, and a dosha that rests on the Lagna is called neither present nor absent.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from runtime import is_id_twin, structured_markdown

# The names used on the API reference page "Names and ids". Every chart has a
# Gulika; what the API reports is Gulika in one of five houses.
_NAMES = {
    "kaal_sarp": "Kaal Sarp Dosha",
    "kaal_amrit": "Kaal Amrit Yoga",
    "guru_chandal": "Guru Chandal Dosha",
    "gulika": "Gulika in a sensitive house",
}
_SIGNS = ("Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya", "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena")
_WEEKDAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
# Compares two charts, so the answer for one chart can only say that it was not checked.
_TWO_CHARTS = frozenset({"nadi_dosha"})
# Without a birth time only these can be called absent as a plain fact: no Moon and no Lagna in their rules (for Mangal
# Dosha, only where it is canceled whatever the Lagna is). A dosha that is new here is taken to rest on the Moon.
_SAME_ALL_DAY = frozenset({"mangal_dosha", "guru_chandal", "shrapit_dosha"})
_NOT_FROM_THE_MOON = _SAME_ALL_DAY | {"shani_dosha", "nadi_dosha"}
# What a line rests on, as it is said behind the line when the birth time is not known.
FIXED, LAGNA, MOON = "", " (for sunrise only)", " (for the Moon at sunrise)"
# The API's short reasons, in words that need no rulebook beside them, and the name of a field inside a text.
PLAIN_WORDS = {
    "Ascendant-specific cancellation (Yogakaraka Lagna)":
        "the Lagna is Karka or Simha, for which Mars is a yogakaraka (a very helpful planet)",
    "House-specific sign exception (#79 cond 4)": "Mars is in a sign that is an exception for its house from the Lagna",
    "Ascendant-specific reduction (Mars as Lagna lord): severity lowered one tier (#79 cond 5)":
        "Mars rules the Lagna, so the severity is one step lower",
    "deep_gandanta": "deep gandanta",
}
# These cancel Mangal Dosha from every point, whatever the Lagna is.
_CANCELS_ANYWHERE = frozenset({"Mars in own sign or exaltation", "Jupiter aspects or conjoins Mars", "Venus aspects or conjoins Mars"})
_SOURCES = {"External": "later tradition, not the classical texts"}
_DIGNITIES = {"own": "in its own sign", "exalted": "exalted", "debilitated": "debilitated", "neutral": "in a neutral sign"}
_PROPER = re.compile(r"\b(sun|moon|mars|mercury|jupiter|venus|saturn|rahu|ketu|lagna|sade sati)\b")
# Shown in their own place, not in the list of details.
_OWN_PLACE = frozenset({"present", "types", "needs_birth_time", "interpretation_summary", "keywords", "remedies", "details"})

Line = tuple[str, str]  # the text, and FIXED, LAGNA or MOON


def _name(key: str) -> str:
    return _NAMES.get(key) or key.replace("_", " ").title()


def _field(key: Any) -> str:
    """``from_moon`` -> ``from Moon``."""
    return _PROPER.sub(lambda m: m.group(0).title(), str(key).replace("_", " "))


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _plain(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    text = str(value)
    for code, words in PLAIN_WORDS.items():
        text = text.replace(code, words)
    return text


def _line(value: Any) -> str:
    """One line for a value of any shape."""
    if isinstance(value, dict):
        shown = {k: v for k, v in value.items() if not _is_empty(v) and not is_id_twin(k, value)}
        return "; ".join(f"{_field(k)}: {_line(v)}" for k, v in shown.items())
    if isinstance(value, list):
        inner = [_line(v) for v in value if not _is_empty(v)]
        return (" | " if any(isinstance(v, dict) for v in value) else ", ").join(x for x in inner if x)
    return _plain(value)


def _th(house: int) -> str:
    """1 -> ``1st``; only a house from 1 to 12."""
    if isinstance(house, bool) or not isinstance(house, int) or not 1 <= house <= 12:
        raise ValueError(house)
    return f"{house}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(house, 'th') }"


def _and(items: Iterable[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError(value)
    return _plain(value)


def _yes(value: Any) -> str:
    if not isinstance(value, bool):
        raise TypeError(value)
    return "yes" if value else "no"


def _items(value: Any) -> list[Any]:
    if value is not None and not isinstance(value, list):
        raise TypeError(value)
    return value or []


class _Facts:
    """The details of one dosha, and which of them have been told."""

    def __init__(self, block: dict[str, Any]) -> None:
        self.block = block
        self.details: dict[str, Any] = block["details"]
        self.told: set[str] = set()

    def take(self, *keys: str) -> Any:
        """The value of a field that a line is about to say (the values, for more than one)."""
        self.told.update(keys)
        values = [self.details.get(k) for k in keys]
        return values[0] if len(keys) == 1 else values

    def said(self, key: str, holds: bool) -> None:
        """Marks a field that another line already says; ``holds`` checks that it does."""
        if holds:
            self.told.add(key)

    def source(self) -> list[Line]:
        tier = self.take("source_tier")
        if tier is not None and not isinstance(tier, str):
            raise TypeError(tier)
        return [(f"Source: {_SOURCES.get(tier, tier)}", FIXED)] if tier else []


# --- one teller for each dosha -------------------------------------------------------------


def _lagna_if(needs: bool) -> str:
    return LAGNA if needs else FIXED


def _names_lagna(value: Any) -> bool:
    return bool(re.search(r"\b(Lagna|Ascendant)\b", _plain(value)))


def _mangal(f: _Facts) -> list[Line]:
    d = f.details
    rows = {r["ref"]: r for r in _items(f.take("per_reference"))}
    houses = {"Lagna": f.take("mars_house"), "Moon": f.take("moon_house"), "Venus": f.take("venus_house")}
    every = _items(f.take("cancellations"))
    if set(rows) - set(houses):
        raise ValueError(rows)
    lines: list[Line] = [(_text(f.take("description")), LAGNA)] if d.get("description") else []
    if f.block.get("needs_birth_time") and (sure := [x for x in every if x in _CANCELS_ANYWHERE]):
        lines.insert(0, (f"Whatever the Lagna is, Mangal Dosha is not present: {'; '.join(sure)}", FIXED))
    if not rows:
        order = ("Moon", "Venus", "Lagna")  # the one that needs the birth time last, next to that remark
        where = ", ".join(f"{_th(houses[p])} from {'the ' if p != 'Venus' else ''}{p}" for p in order if houses[p])
        lines.append((f"House of Mars: {where}", LAGNA))
    said: list[Any] = []  # the cancellations told with their own point
    for ref, house in houses.items() if rows else ():
        rests_on = {"Lagna": LAGNA, "Moon": MOON}.get(ref, FIXED)
        start = f"From {'the ' if ref != 'Venus' else ''}{ref}: Mars in the {_th(house)} house"
        row = rows.get(ref)
        if row is None:
            lines.append((f"{start}, which is not a Mangal Dosha house", rests_on))
            continue
        if row["mars_house"] != house or set(row) - {"ref", "ref_id", "mars_house", "severity", "cancelled", "cancelled_by"}:
            raise ValueError(row)
        by = row["cancelled_by"] or []
        # The dosha stands while one point is canceled: the reason goes with that point. Else it is said once, below.
        own_reason = bool(by) and (by != every or f.block["present"] is True)
        said += by if row["cancelled"] and own_reason else []
        state = "not canceled" if not row["cancelled"] else f"canceled by: {'; '.join(map(_line, by))}" if own_reason else "canceled"
        # A Karka or Simha Lagna cancels it from every point, so "not canceled" needs the Lagna too.
        lines.append((f"{start}; severity {row['severity']}; {state}", LAGNA if not row["cancelled"] or _names_lagna(by) else rests_on))
    every = [r for r in every if r not in said]
    if any(r not in (d.get("description") or "") for r in every):
        lines.append((f"Canceled by: {'; '.join(map(_line, every))}", _lagna_if(_names_lagna(every))))
    if severity := f.take("severity"):
        severity = _text(severity)
        # Beside other points, unless the Lagna's own line has just said "canceled" while another point's has not.
        named = "Lagna" in rows and len(rows) > 1 and rows["Lagna"]["cancelled"] is not f.block["present"]
        whose = " (taken from the Lagna)" if named else ""
        lines.append((f"Severity{' before the cancellation' if _canceled(f.block) else ''}: {severity}{whose}", LAGNA))
    lines += [(_line(note), _lagna_if(_names_lagna(note))) for note in _items(f.take("notes"))]
    if rows:
        lines.append((f"Mars retrograde: {_yes(f.take('retrograde_potency'))}", FIXED))
    f.said("retrograde_potency", not rows and d.get("retrograde_potency") is False)
    f.said("present_by_placement", d.get("present_by_placement") is bool(rows))
    f.said("reference_points", d.get("reference_points") == list(rows))
    f.said("from_moon", d.get("from_moon") is ("Moon" in rows))
    f.said("from_venus", d.get("from_venus") is ("Venus" in rows))
    f.said("benefic_aspects_not_counted", all(x in d["notes"] for x in _items(d.get("benefic_aspects_not_counted"))))
    if d.get("d9_present") is None and (note := f.take("d9_note")):
        lines.append((_text(note), FIXED))
    return lines


def _from_a_house(condition: Any) -> bool:
    """True for a Saturn condition that names a house, so it depends on the Lagna."""
    return bool(re.search(r"\bhouse\b", str(condition)))


def _shani(f: _Facts) -> list[Line]:
    d = f.details
    afflicted, conditions = f.take("natal_saturn_affliction"), _items(f.take("affliction_conditions"))
    f.said("natal_afflicted", d.get("natal_afflicted") is afflicted)
    lines: list[Line] = [(f"Saturn afflicted at birth: {_yes(afflicted)}", _lagna_if(all(map(_from_a_house, conditions))))]
    lines += [(f"What afflicts Saturn: {_line(c)}", _lagna_if(_from_a_house(c))) for c in conditions]
    if dignity := f.take("saturn_dignity"):
        lines.append((f"Saturn by sign: {_DIGNITIES.get(dignity) or _text(dignity)}", FIXED))
    if (house := f.take("saturn_house")) is not None:
        place = f"Saturn in the {_th(house)} house"
        if f"Saturn in house {house}" not in conditions:  # else said just now
            lines.append((place, LAGNA))
    if d.get("sade_sati_from_natal") is False:  # a constant: a birth chart alone cannot say it
        f.take("sade_sati_from_natal")
        f.said("sade_sati_note", d.get("sade_sati_note") == "Transit-based — see Gochar endpoint")
        lines.append(("Sade Sati: not checked here; it depends on where Saturn is now (asterwise_check_sade_sati)", FIXED))
    return lines


def _nodes_axis(f: _Facts) -> list[Line]:
    """Kaal Sarp and Kaal Amrit."""
    d = f.details
    start, end = {"Rahu→Ketu": ("Rahu", "Ketu"), "Ketu→Rahu": ("Ketu", "Rahu")}[d["orientation"]]
    note = _text(f.take("note"))
    f.said("orientation", f"from {start} forward to {end}" in note)
    lines: list[Line] = [(note, MOON)]  # the Moon is one of the seven
    if types := _items(f.block.get("types")):
        lines.append((f"Type: {_line(types)}, named after the house of Rahu", LAGNA))
        f.said("type", d.get("type") in types)
    rahu, ketu = (_SIGNS[s] for s in f.take("rahu_sign", "ketu_sign"))
    lines.append((f"Rahu in {rahu}, Ketu in {ketu}", FIXED))
    if house := f.take("rahu_house"):
        lines.append((f"Rahu in the {_th(house)} house", LAGNA))
    f.said("types", True)
    f.said("method", d.get("method") == "sign-enclosure-inclusive" and "(inclusive)" in note)
    return lines + f.source()


def _grahan(f: _Facts) -> list[Line]:
    said = _text(f.take("description"))
    rests_on = MOON if "Chandra" in f"{said} {f.block.get('types')}" else FIXED
    lines: list[Line] = [(said, rests_on)]
    lines += [(f"Type: {t}", rests_on) for t in f.block.get("types") or [] if t not in said]
    f.said("types", True)
    f.said("method", f.details.get("method") == "same-sign" and "in the same sign" in said)
    return lines + f.source()


def _guru_chandal(f: _Facts) -> list[Line]:
    d = f.details
    said = _text(f.take("description"))
    lines: list[Line] = [(said, FIXED)]
    kinds = {f"Guru Chandal (with {node})": node for node in ("Rahu", "Ketu") if _yes(d[f"with_{node.lower()}"]) == "yes"}
    if list(kinds) != (f.block.get("types") or []) or not all(node in said for node in kinds.values()):
        raise ValueError(f.block.get("types"))
    f.take("with_rahu", "with_ketu", "types")
    f.said("primary_conjunction", d.get("primary_conjunction") is True and "in the same sign" in said)
    f.said("secondary_aspect", d.get("secondary_aspect") is False)  # there is no aspect variant; a constant
    lines.append((f"Eased by Jupiter being exalted or in its own sign: {_yes(f.take('mitigated'))}", FIXED))
    return lines + f.source()


def _kemadruma(f: _Facts) -> list[Line]:
    d = f.details
    said = _text(f.take("description"))
    f.said("formed", d.get("formed") is ("Not formed" not in said))
    for key in ("cancellations", "planets_with_or_beside_moon", "kendra_from_lagna"):
        f.said(key, all(str(x) in said for x in _items(d.get(key))))
    return [(said, LAGNA if d.get("formed") else MOON)]


def _papa_kartari(f: _Facts) -> list[Line]:
    lines: list[Line] = []
    for who, hemmed, beside in (("Lagna", "lagna", "lagna_flanks"), ("Moon", "chandra", "chandra_flanks")):
        rests_on = LAGNA if who == "Lagna" else MOON
        lines.append((f"{who} hemmed in by malefics: {_yes(f.take(hemmed))}", rests_on))
        flanks = {k: _items(v) for k, v in (f.take(beside) or {}).items() if v and not k.endswith("_ids")}
        if set(flanks) - {"twelfth", "second"}:
            raise ValueError(flanks)
        if flanks:
            places = ", ".join(f"{_and(flanks[k])} in the {n} from it" for k, n in (("twelfth", "12th"), ("second", "2nd")) if k in flanks)
            lines.append((f"Planets beside the {who}: {places}", rests_on))
    lines.append((f"Malefics in this chart: {_line(_items(f.take('malefics')))}", MOON))
    houses = [int(h) for h, yes in f.take("per_house_flags").items() if yes]
    which = f"the {_and(map(_th, houses))}" if houses else "none"
    lines.append((f"{'House' if len(houses) == 1 else 'Houses'} hemmed in by malefics "
                  f"(only the Lagna and the Moon count for the dosha): {which}", LAGNA))
    f.said("notes", (f.details.get("notes") or []) == [f"H{h} hemmed" for h in houses])
    return lines


def _pitru(f: _Facts) -> list[Line]:
    d = f.details
    lines: list[Line] = []
    rows = _items(f.take("combinations_detail"))
    for row in rows:
        if set(row) - {"combination", "verse", "description", "factors", "weight"} or row.get("weight") not in (None, 1) or str(row.get("verse") or "") not in row["combination"]:
            raise ValueError(row)
        lines.append((f"{row['combination']}: {row['description']}", LAGNA))
        lines.append((f"How it formed here: {'; '.join(map(_text, row['factors']))}", LAGNA))
    names = [row["combination"] for row in rows]
    f.said("combinations", (d.get("combinations") or []) == names)
    f.said("factors", all(any(x in row["factors"] for row in rows) for x in _items(d.get("factors"))))
    f.said("description", bool(names) and d.get("description") == "; ".join(names))
    if "description" not in f.told and (said := f.take("description")):
        lines.insert(0, (_line(said), LAGNA))
    if general := _items(f.take("indicators")):
        lines.append((f"General conditions of the Sun and the 9th lord, which on their own do not make the dosha: {'; '.join(map(_text, general))}", LAGNA))
    return lines


def _gandmool(f: _Facts) -> list[Line]:
    said = _text(f.take("description"))
    f.said("nakshatra", str(f.details.get("nakshatra")) in said)
    pada, junction = f.take("pada", "deep_gandanta")
    if pada not in (1, 2, 3, 4):
        raise ValueError(pada)
    return [(said, MOON), (f"Pada: {pada}", MOON),
            (f"In the pada at the junction itself (deep gandanta): {_yes(junction)}", MOON)]


def _gulika(f: _Facts) -> list[Line]:
    sign, longitude, house, sensitive = f.take("sign_name", "longitude", "house", "dosha_sensitive")
    if not (isinstance(longitude, float) and sign == _SIGNS[int(longitude // 30)]) or sensitive is not (house in (1, 5, 7, 8, 9)):
        raise ValueError(sign, longitude, house, sensitive)
    f.said("sign_index", f.details.get("sign_index") == int(longitude // 30))
    lines: list[Line] = [
        (f"Gulika in the {_th(house)} house; the sensitive ones are the 1st, 5th, 7th, 8th and 9th", LAGNA),
        (f"Gulika at {_plain(longitude % 30)}° {sign} (longitude {_plain(longitude)}°)", LAGNA),
    ]
    part, period, weekday = f.take("portion_1based", "period", "vedic_weekday")
    if part is not None and period is not None and weekday is not None:
        if part not in range(1, 9) or period not in ("day", "night"):
            raise ValueError(part, period)
        lines.append((f"Worked out from part {part} of 8 of the {period}; the weekday, counted from sunrise to sunrise, is {_WEEKDAYS[weekday]}", LAGNA))
    else:
        f.told -= {"portion_1based", "period", "vedic_weekday"}
    return lines


def _nadi(f: _Facts) -> list[Line]:
    """The API names its own address; a chat needs the tool."""
    return [(_text(f.take("note")).replace("/v1/astro/matchmaking", "asterwise_get_compatibility"), FIXED)]


def _plain_list(f: _Facts, otherwise: str) -> list[Line]:
    """Every field that has not been told, under its own name; in a dosha that needs the birth time, each may rest on it."""
    rests_on = LAGNA if f.block.get("needs_birth_time") else otherwise
    lines: list[Line] = []
    first = f.details.get("description")
    if not _is_empty(first) and "description" not in f.told:
        lines.append((_line(first), rests_on))
    if f.block.get("types") and "types" not in f.told:
        lines.append((f"Type: {_line(f.block['types'])}", rests_on))
    extra = {k: v for k, v in f.block.items() if k not in _OWN_PLACE}
    for source in ({k: v for k, v in f.details.items() if k != "description" and k not in f.told}, extra):
        for key, value in source.items():
            if not _is_empty(value) and not is_id_twin(key, {**f.details, **f.block}) and (text := _line(value)):
                lines.append((f"{_sentence(_field(key))}: {text}", rests_on))
    return lines


_TELLERS: dict[str, Callable[[_Facts], list[Line]]] = {
    "mangal_dosha": _mangal,
    "shani_dosha": _shani,
    "kaal_sarp": _nodes_axis,
    "kaal_amrit": _nodes_axis,
    "grahan_dosha": _grahan,
    "guru_chandal": _guru_chandal,
    "shrapit_dosha": lambda f: [(_text(f.take("description")), FIXED), *f.source()],
    "kemadruma_dosha": _kemadruma,
    "papa_kartari": _papa_kartari,
    "pitru_dosha": _pitru,
    "gandmool_dosha": _gandmool,
    "gulika": _gulika,
    "nadi_dosha": _nadi,
}


def _told(key: str, block: dict[str, Any], *, no_time: bool) -> list[str]:
    facts = _Facts(block)
    lines: list[Line] = []
    if key in _TELLERS and not _is_empty(block["details"]):
        try:
            lines = _TELLERS[key](facts)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            # The API sent something this teller does not know: show the fields as they are.
            facts, lines = _Facts(block), []
    lines += _plain_list(facts, FIXED if key in _NOT_FROM_THE_MOON else MOON)
    return [f"- {_sentence(text)}{rests_on if no_time else ''}" for text, rests_on in lines if text]


def _texts(block: dict[str, Any], *, only_if: bool = False) -> list[str]:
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
    return ["", "What it means, if the real birth time confirms it:", *lines] if lines and only_if else lines


def _canceled(block: dict[str, Any]) -> bool:
    return not block["present"] and bool(block["details"].get("cancellations"))


def _texts_in(value: Any) -> list[str]:
    """The texts of a list; nothing for any other shape."""
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _group(key: str, block: dict[str, Any]) -> str:
    """Where a dosha stands. Without a birth time, one that rests on the Lagna is not decided."""
    d, present = block["details"], block["present"]
    if block.get("needs_birth_time"):
        if key == "kaal_sarp" and present:
            return "present"  # it is by sign; only the name of its type follows the Lagna
        if key == "shani_dosha" and not all(map(_from_a_house, _texts_in(d.get("affliction_conditions")))):
            return "present"
        if key == "papa_kartari" and d.get("chandra") is True:
            return "present"  # the Moon is hemmed in, whatever the Lagna
        if key == "mangal_dosha" and _CANCELS_ANYWHERE.intersection(_texts_in(d.get("cancellations"))):
            # Never present; from the Moon or Venus it did form, from the Lagna alone nobody can say.
            return "canceled" if d.get("from_moon") or d.get("from_venus") else "absent"
        return "undecided"
    if present:
        return "present"
    return "canceled" if _canceled(block) else "two charts" if key in _TWO_CHARTS else "absent"


def _at_sunrise(key: str, block: dict[str, Any], group: str) -> str:
    """Without a birth time: MOON for a dosha that stands in its group because of where the Moon is.

    The Moon changes its nakshatra on most days and its sign on many.
    """
    d = block["details"]
    if group == "absent":
        return FIXED if key in _SAME_ALL_DAY else MOON
    if group == "canceled":  # Mangal Dosha: canceled whatever the time, but formed from the Moon alone it may not form at all
        return FIXED if d.get("from_venus") else MOON
    if group != "present":
        return FIXED
    if key == "grahan_dosha":  # the Sun with a node lasts all day
        return MOON if all("Chandra" in str(t) for t in block.get("types") or ["Chandra"]) else FIXED
    return FIXED if key in _NOT_FROM_THE_MOON else MOON


def _as_expected(doshas: Any) -> bool:
    """True when every dosha says yes or no and carries its details as an object and its types as a list."""
    return isinstance(doshas, dict) and bool(doshas) and all(
        isinstance(b, dict) and isinstance(b.get("present"), bool) and isinstance(b.get("details") or {}, dict)
        and isinstance(b.get("types") or [], list)
        for b in doshas.values()
    )


def doshas_md(payload: dict[str, Any]) -> str:
    """Markdown for the answer of ``/v1/astro/dosha`` (old names already taken out)."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not _as_expected(data.get("doshas")):
        return structured_markdown("Doshas", payload)
    doshas = {k: {**v, "details": v.get("details") or {}} for k, v in data["doshas"].items()}
    no_time = data.get("birth_time_provided") is False or any(b.get("needs_birth_time") for b in doshas.values())
    groups: dict[str, list[str]] = {"present": [], "canceled": [], "undecided": [], "absent": [], "two charts": []}
    for key, block in doshas.items():
        groups[_group(key, block)].append(key)

    # Per dosha, what its place in the list rests on; nothing to say when the birth time is known.
    marks = {k: _at_sunrise(k, doshas[k], g) if no_time else FIXED for g, keys in groups.items() for k in keys}

    def listed(key: str, group: str) -> str:
        remarks = [marks[key].strip(" ()")] if marks[key] and group not in ("absent", "present") else []
        if key == "kaal_amrit" and group == "present":
            remarks.append("the mirror of Kaal Sarp, not a dosha")
        if key == "kaal_sarp" and group == "present" and doshas[key].get("needs_birth_time"):
            remarks.append("its type needs the birth time")
        if key == "mangal_dosha" and group == "present" and not no_time and (severity := doshas[key]["details"].get("severity")):
            remarks.append(f"severity: {_line(severity)}")
        return f"{_name(key)} ({'; '.join(remarks)})" if remarks else _name(key)

    def names(group: str, *only: str) -> str:
        return ", ".join(listed(k, group) for k in groups[group] if not only or marks[k] in only)

    sure, at_sunrise = names("present", FIXED), names("present", MOON)
    lines = ["## Doshas", "", f"- **Present**: {sure or ('none for certain' if no_time else 'none')}"]
    if at_sunrise:
        lines.append(f"- **Present for the Moon at sunrise (the birth time is needed to be sure)**: {at_sunrise}")
    if groups["canceled"]:
        lines.append(f"- **Formed, but canceled**: {names('canceled')}")
    if groups["undecided"]:
        lines.append(f"- **Not decided without the birth time**: {names('undecided')}")
    if absent := names("absent", FIXED):
        lines.append(f"- **Not present**: {absent}")
    if absent := names("absent", MOON):
        lines.append(f"- **Not present for the Moon at sunrise (the birth time is needed to be sure)**: {absent}")
    if groups["two charts"]:
        lines.append(f"- **Not checked, because it compares two charts**: {names('two charts')}")
    if no_time:
        lines += ["", "**No birth time was given**, so this answer is worked out for sunrise at the birth place on that day. The lines marked "
                  "\"for sunrise only\" depend on the Lagna and are not facts about this person. The Moon moves on during the day "
                  "too: at the real birth time its sign or nakshatra can be different, and with it the lines marked "
                  "\"for the Moon at sunrise\". Now and then the Sun or another planet also changes sign that day, or comes so close to the Sun that it is combust."]

    for group, state in (("present", "present"), ("canceled", "formed, but canceled"),
                         ("undecided", "not decided without the birth time")):
        for key in groups[group]:
            block = doshas[key]
            lines += ["", f"### {_name(key)}: {state}{marks[key]}", *_told(key, block, no_time=no_time),
                      *_texts(block, only_if=group == "undecided" or bool(marks[key]))]

    for group, title in (("absent", "Not present: what was checked"), ("two charts", "Not checked for one chart")):
        notes = [(key, [*_told(key, doshas[key], no_time=no_time), *filter(None, _texts(doshas[key]))]) for key in groups[group]]
        if any(found for _, found in notes):
            lines += ["", f"### {title}"]
            for key, found in notes:
                if found:
                    lines += [f"- **{_name(key)}**", *(f"  {line}" for line in found)]

    rest = {k: v for k, v in data.items() if k != "doshas" and not _is_empty(v)}
    if isinstance(rest.get("birth_time_provided"), bool) and rest["birth_time_provided"] is not no_time:
        del rest["birth_time_provided"]  # said above, or nothing was missing
    if data is not payload:
        # A notice the API puts beside the data; the two fields every answer has say nothing here.
        rest |= {k: v for k, v in payload.items() if k not in ("data", "success") and not (k == "message" and v == "success") and not _is_empty(v)}
    if rest:
        lines.append("")
        lines += [f"- {_sentence(_field(k))}: {_line(v)}" for k, v in rest.items()]
    return "\n".join(lines)
