"""An API answer laid out for a person to read.

The JSON answer of a tool keeps every field. The readable answer says the same
thing once: no empty fields, no id beside its own name, no second clock for the
same moment, similar items as one table, and times and numbers as people write
them. Nothing here works anything out: a value is shown, shortened or left out
because its twin is shown.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

_MOMENT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$")
_DAY_FIRST = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_CLOCK = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")
_CODE_WORD = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$")
# A position is cut, never rounded: 29.998 degrees of Aries must not read as 30.
_POSITION = re.compile(r"degree|longitude|cusp|latitude|declination")
# Keys whose value is passed back to a tool as it stands.
_VERBATIM = re.compile(r"(^|_)(slug|id|ids|key|code|url|query|timezone)$")
_SHORT_LABELS = {"Mc": "MC", "Ic": "IC", "Utc": "UTC", "Kp": "KP", "Id": "ID", "Ids": "IDs", "Jd": "JD"}
_ENGLISH = frozenset({
    "aries", "taurus", "gemini", "cancer", "leo", "virgo",
    "libra", "scorpio", "sagittarius", "capricorn", "aquarius", "pisces",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
})
TITLE_KEYS = ("name", "planet", "title", "label", "date", "yogini", "sign", "lord", "type", "event", "house", "number")

_MAX_COLUMNS = 20
_MAX_CELL = 90
_MAX_INLINE_FIELDS = 6
_MAX_INLINE_CHARS = 160


def label_for(key: str, labels: dict[str, str] | None = None) -> str:
    """``rahu_kaal`` as ``Rahu Kaal``; ``labels`` wins where a name alone would mislead."""
    if labels and labels.get(key):
        return labels[key]
    return " ".join(_SHORT_LABELS.get(word, word) for word in str(key).replace("_", " ").title().split(" "))


def _slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")


def _flat(value: Any) -> bool:
    return not isinstance(value, (dict, list))


def cut(value: Any) -> str:
    """A position to two decimals, cut and not rounded (29.998 stays below 30)."""
    return _number("degree", value, {}) if isinstance(value, float) else str(value)


def to_the_minute(value: Any) -> str:
    """A moment as ``2026-12-29 17:42 UTC``; anything else as it is."""
    return _Clock(None).write(value) if isinstance(value, str) and _MOMENT.match(value) else str(value)


def year_first(value: Any) -> str:
    """``14/08/1994`` as ``1994-08-14``, the way every tool takes a date; anything else as it is."""
    found = _DAY_FIRST.match(str(value))
    return "-".join(reversed(found.groups())) if found else str(value)


def without_envelope(data: Any) -> Any:
    """The answer itself, without the API's own ``success`` and ``message: success``."""
    if not isinstance(data, dict) or "data" not in data:
        return data
    rest = {
        k: v for k, v in data.items()
        if k != "data" and not (k == "success" and v is True) and not (k == "message" and v == "success")
    }
    if not rest:
        return data["data"]
    return {**rest, **data["data"]} if isinstance(data["data"], dict) else {**rest, "data": data["data"]}


def _said_elsewhere(key: str, value: Any, siblings: dict[str, Any]) -> bool:
    """True when a sibling already tells the reader what ``key`` tells."""

    def has(name: str) -> bool:
        return siblings.get(name) not in (None, "")

    if value is None:
        return True
    if key == "id":
        return has("name") and _slug(value) == _slug(siblings["name"])
    if key == "index":
        return has("name")
    if key.endswith("_ids"):
        return has(f"{key[:-4]}s") or has(key[:-4])
    for ending in ("_id", "_index", "_num"):
        if key.endswith(ending):
            return has(key[: -len(ending)])
    if key.endswith("_utc"):
        return has(key[:-4]) or has(f"{key[:-4]}_at")
    if key.endswith("_jd"):
        return has(key[:-3]) or has(f"{key[:-3]}_date")
    # "start": "17:27" beside "start_at": the full moment of the same start.
    return isinstance(value, str) and bool(_CLOCK.match(value)) and has(f"{key}_at")


def _with_english(key: str, value: Any, siblings: dict[str, Any]) -> Any:
    """``Tula`` as ``Tula (Libra)`` and ``Somvar`` as ``Somvar (Monday)``: the id beside it is the English name."""
    if isinstance(value, list):
        ids = siblings.get(f"{key[:-1]}_ids") if key.endswith("s") else None
        if isinstance(ids, list) and len(ids) == len(value):
            return [_with_english("v", v, {"v_id": i}) for v, i in zip(value, ids)]
        return value
    english = siblings.get(f"{key}_id")
    if isinstance(value, str) and isinstance(english, str) and english in _ENGLISH and _slug(value) != english:
        return f"{value} ({english.title()})"
    return value


def _number(key: str, value: float, siblings: dict[str, Any]) -> str:
    on_earth = key in ("lat", "lon", "latitude") or (key == "longitude" and "latitude" in siblings)
    places = 4 if on_earth or "ayanam" in key else 2
    if _POSITION.search(key) and not on_earth:
        scale = 10**places
        value = int(value * scale) / scale
    elif value and abs(value) < 0.01:
        return f"{value:.2g}"
    text = f"{value:.{places}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


class _Clock:
    """How moments are written: to the minute, with the zone said once when there is only one."""

    def __init__(self, data: Any) -> None:
        self.offsets: set[str] = set()
        self._collect(data)
        self.one_zone = len(self.offsets) == 1

    def _collect(self, node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if not _said_elsewhere(key, value, node):
                    self._collect(value)
        elif isinstance(node, list):
            for value in node:
                self._collect(value)
        elif isinstance(node, str) and _MOMENT.match(node) and node[-6] in "+-" and node[-6:] != "+00:00":
            # +00:00 is always written as UTC, so it needs no note.
            self.offsets.add(node[-6:])

    def note(self) -> str | None:
        return f"Times are local, UTC{next(iter(self.offsets))}, unless marked UTC." if self.one_zone else None

    def write(self, text: str) -> str:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00")) + timedelta(seconds=30)
        zone = ""
        if text.endswith("Z") or text.endswith("+00:00"):
            zone = " UTC"
        elif moment.tzinfo is not None and not self.one_zone:
            zone = f" (UTC{text[-6:]})"
        return f"{moment:%Y-%m-%d %H:%M}{zone}"


def _word(key: str, value: Any, siblings: dict[str, Any], clock: _Clock) -> str:
    """One plain value as text."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return _number(key, value, siblings)
    if not isinstance(value, str):
        return str(value)
    if _MOMENT.match(value):
        return clock.write(value)
    if _DAY_FIRST.match(value):
        return year_first(value)
    if _CODE_WORD.match(value) and not _VERBATIM.search(key):
        return value.replace("_", " ")
    return value


def tidy(node: Any, clock: _Clock, key: str = "", siblings: dict[str, Any] | None = None) -> Any:
    """``node`` with every plain value as text and everything said twice left out."""
    if isinstance(node, dict):
        shown = {}
        for k, v in node.items():
            if _said_elsewhere(str(k), v, node):
                continue
            text = tidy(_with_english(k, v, node), clock, str(k), node)
            plain = k[:-3] if str(k).endswith("_at") else None
            if plain in node:
                # "start_at" stands for "start": one moment, one name, and the
                # minute the API itself rounded to.
                own = node[plain]
                if isinstance(own, str) and _CLOCK.match(own) and isinstance(text, str) and text[10:11] == " ":
                    text = f"{text[:11]}{own[:5]}{text[16:]}"
                k = plain
            shown[k] = text
        return shown
    if isinstance(node, list):
        return [tidy(v, clock, key, siblings) for v in node if v is not None]
    return _word(key, node, siblings or {}, clock)


def _one_line(value: Any) -> str | None:
    """A plain value or a short list of plain values on one line, else None."""
    if isinstance(value, str):
        return value.replace("\n", " ")
    if isinstance(value, list) and all(_flat(v) for v in value):
        if any(v.endswith(".") for v in value):  # sentences: one line each
            return value[0].replace("\n", " ") if len(value) == 1 else None
        return ", ".join(value) if value else "none"
    return None


def _fields(items: dict[str, Any], labels: dict[str, str]) -> str | None:
    """A small object as ``Start: 17:27; End: 19:05``, or None when it does not fit on one line."""
    if not items or len(items) > _MAX_INLINE_FIELDS:
        return None
    parts = []
    for k, v in items.items():
        text = _one_line(v)
        if text is None:
            return None
        parts.append(f"{label_for(k, labels)}: {text}")
    line = "; ".join(parts)
    return line if len(line) <= _MAX_INLINE_CHARS else None


def _table(rows: list[dict[str, Any]], indent: str, labels: dict[str, str]) -> str | None:
    """Similar objects as one table, or None when they are not alike.

    What does not fit in a cell (a long note, a list inside a row) follows the
    table, under the name of its row.
    """
    columns = list(dict.fromkeys(k for row in rows for k in row))
    if len(rows) < 2:
        return None
    cells = [{k: _one_line(row[k]) if k in row else "–" for k in columns} for row in rows]
    below = [k for k in columns if any(row[k] is None or len(row[k]) > _MAX_CELL for row in cells)]
    inside = [k for k in columns if k not in below]
    if not 2 <= len(inside) <= _MAX_COLUMNS or (below and inside[0] not in TITLE_KEYS):
        return None
    if sum(k in row for row in rows for k in inside) < 0.6 * len(rows) * len(inside):
        return None
    lines = []
    same = [k for k in inside if len(rows) > 2 and len({row[k] for row in cells}) == 1]
    shown = [k for k in inside if k not in same]
    if same and len(shown) >= 2 and (not below or shown[0] == inside[0]):
        lines.append(f"{indent}The same for every row: " + "; ".join(f"{label_for(k, labels)}: {cells[0][k]}" for k in same))
        lines.append("")
    else:
        shown = inside
    lines.append(f"{indent}| " + " | ".join(label_for(k, labels) for k in shown) + " |")
    lines.append(f"{indent}|" + " - |" * len(shown))
    lines.extend(f"{indent}| " + " | ".join(row[k].replace("|", "/") for k in shown) + " |" for row in cells)
    first = inside[0]
    for k in [k for k in below if all(isinstance(row.get(k, {}), dict) for row in rows)]:
        # A small object inside every row: a second table with the same first column.
        second = _table([{first: row[first], **row[k]} for row in rows if row.get(k)], indent, labels)
        if second is not None:
            below.remove(k)
            lines += ["", f"{indent}**{label_for(k, labels)}**", "", second]
    if below:
        lines.append("")
        for row, text in zip(rows, cells):
            rest = {k: row[k] for k in below if row.get(k)}
            if rest:
                lines.append(f"{indent}- **{text[inside[0]]}**")
                lines.append(_lay_out(rest, len(indent) // 2 + 1, labels))
    return "\n".join(lines)


def _lay_out(node: Any, depth: int, labels: dict[str, str]) -> str:
    indent = "  " * depth
    if isinstance(node, dict):
        parts = []
        for k, v in node.items():
            label = label_for(k, labels)
            line = _one_line(v) if not isinstance(v, dict) else _fields(v, labels)
            if line is not None and (isinstance(v, str) or len(line) <= _MAX_INLINE_CHARS):
                parts.append(f"{indent}- **{label}**: {line}")
            elif not v:
                parts.append(f"{indent}- **{label}**: none")
            else:
                parts.append(f"{indent}- **{label}**")
                parts.append(_lay_out(v, depth + 1, labels))
        return "\n".join(parts)
    if isinstance(node, list):
        if not node:
            return f"{indent}none"
        if all(isinstance(item, dict) for item in node):
            table = _table(node, indent, labels)
            if table is not None:
                # A table right under a list line would be read as part of that line.
                return f"\n{table}\n"
        parts = []
        for number, item in enumerate(node, 1):
            if isinstance(item, dict):
                title_key = next((k for k in TITLE_KEYS if isinstance(item.get(k), str)), None)
                title = item[title_key] if title_key else str(number)
                rest = {k: v for k, v in item.items() if k != title_key}
                line = _fields(rest, labels)
                parts.append(f"{indent}- **{title}**" + (f": {line}" if line else ""))
                if not line and rest:
                    parts.append(_lay_out(rest, depth + 1, labels))
            elif isinstance(item, list):
                parts.append(f"{indent}- {number}")
                parts.append(_lay_out(item, depth + 1, labels))
            else:
                parts.append(f"{indent}- {item}")
        return "\n".join(parts)
    return f"{indent}{node}"


def readable(data: Any, labels: dict[str, str] | None = None) -> str:
    """The body of a readable answer."""
    inner = without_envelope(data)
    clock = _Clock(inner)
    body = _lay_out(tidy(inner, clock), 0, labels or {})
    note = clock.note()
    return re.sub(r"\n{3,}", "\n\n", f"{note}\n\n{body}" if note else body)
