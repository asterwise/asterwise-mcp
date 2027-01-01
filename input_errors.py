"""What a caller reads when a tool's input does not fit.

Pydantic's own report names its error types and links to its website. A person
or an assistant needs three things: which input, what is wrong with it, and
what it should look like.
"""

from __future__ import annotations

from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as BadArguments
from fastmcp.server.middleware import Middleware
from fastmcp.utilities.json_schema import dereference_refs
from pydantic import ValidationError

from models import BY_BIRTH, BY_NAKSHATRA, BirthData, NakshatraPerson

_FORMATS = {
    "date": "a date as YYYY-MM-DD, for example 1994-08-14",
    "time": "a 24-hour time as HH:MM, for example 06:20",
    "nakshatra_pada": "the quarter of the nakshatra, 1 to 4",
}
_LIMITS = {
    "less_than_equal": ("le", "at most"),
    "less_than": ("lt", "less than"),
    "greater_than_equal": ("ge", "at least"),
    "greater_than": ("gt", "more than"),
}


def _expected(name: str) -> str | None:
    return next((text for word, text in _FORMATS.items() if name == word or name.endswith(f"_{word}")), None)


def _named_fields(inputs: dict[str, Any], name: str) -> str:
    """The fields of an input that a caller has to name: the needed ones, with the usual ones of a birth."""
    ways = [inputs.get(name, {}), *inputs.get(name, {}).get("anyOf", ())]
    way = next((w for w in ways if w.get("properties")), {})
    usual = _BIRTH_FIELDS.split(", ")
    return ", ".join(f for f in way.get("properties", usual) if f in usual or f in way.get("required", ()))


def _line(error: dict[str, Any], inputs: dict[str, Any]) -> str:
    if error.get("type") == "both_ways":
        return str(error["msg"])
    where = ".".join(str(part) for part in error.get("loc", ())) or "input"
    name = where.rsplit(".", 1)[-1]
    kind = str(error.get("type", ""))
    given = error.get("input")
    context = error.get("ctx") or {}
    if kind in ("missing", "missing_argument"):
        expected = _expected(name)
        return f"{where} is missing" + (f": it takes {expected}." if expected else ".")
    if kind in ("unexpected_keyword_argument", "extra_forbidden"):
        known = f" Its inputs are: {', '.join(inputs)}." if inputs and "." not in where else ""
        return f"{where} is not an input of this tool.{known}"
    if kind in _NO_FIELDS:
        either = " or nakshatra and nakshatra_pada" if error.get("either") else ""
        return f"{where}: give named fields: {_named_fields(inputs, name)}{either}."
    if given is None and kind.endswith("_type"):
        expected = _expected(name)
        return f"{where} is empty" + (f": it takes {expected}." if expected else ".")
    shown = f"'{given}'" if isinstance(given, (str, int, float)) and len(str(given)) <= 60 else "the value"
    if kind == "string_pattern_mismatch":
        expected = _expected(name)
        return f"{where}: {shown} is not {expected}." if expected else f"{where}: {shown} is not in the right form."
    if kind == "enum":
        return f"{where}: {shown} is not one of {context.get('expected')}."
    if kind in _LIMITS:
        key, words = _LIMITS[kind]
        return f"{where}: {shown} is out of range; it must be {words} {context.get(key)}."
    message = str(error.get("msg", "is not valid")).removeprefix("Value error, ").rstrip(".")
    return f"{where}: {message}."


_BIRTH_FIELDS = "date, time, lat, lon, timezone"
_NO_FIELDS = ("model_type", "model_attributes_type", "dict_type")  # a text or a list where named fields are needed
_EITHER_OR = (
    "{person}: give the birth details (" + _BIRTH_FIELDS + ", ayanamsa) or nakshatra and nakshatra_pada, not both. "
    "Use the nakshatra when the birth time is not known."
)


def _by_person(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The errors without the name of the way a person was given; a person given both ways has one error."""
    both = {
        error["loc"][0] for error in errors
        if len(error["loc"]) == 3 and error["loc"][1] in (BY_BIRTH, BY_NAKSHATRA) and error["type"] == "extra_forbidden"
        and (error["loc"][1] == BY_BIRTH) == (error["loc"][2] in NakshatraPerson.model_fields)
        and error["loc"][2] in (*BirthData.model_fields, *NakshatraPerson.model_fields)
    }
    out = [{"type": "both_ways", "loc": (), "msg": _EITHER_OR.format(person=person)} for person in sorted(both)]
    for error in errors:
        where = error["loc"]
        if len(where) > 1 and where[1] in (BY_BIRTH, BY_NAKSHATRA):
            if where[0] in both:
                continue
            error = {**error, "loc": (where[0], *where[2:]), "either": True}
        out.append(error)
    return out


def input_error_text(exc: ValidationError, inputs: dict[str, Any]) -> str:
    """The whole report, one line per input. ``inputs``: the tool's own, by name, as its schema has them."""
    errors = _by_person(exc.errors(include_url=False))
    return "The tool did not run, because its input needs a fix.\n" + "\n".join(
        f"- {_line(error, inputs)}" for error in errors
    )


class ReadableInputErrors(Middleware):
    async def on_call_tool(self, context, call_next):
        try:
            return await call_next(context)
        except (BadArguments, ValidationError) as exc:
            report = exc if isinstance(exc, ValidationError) else exc.__cause__
            if not isinstance(report, ValidationError):
                raise
            inputs: dict[str, Any] = {}
            if context.fastmcp_context is not None:
                tool = await context.fastmcp_context.fastmcp.get_tool(context.message.name)
                inputs = dereference_refs(tool.parameters or {}).get("properties", {}) if tool else {}
            raise ToolError(input_error_text(report, inputs)) from None
