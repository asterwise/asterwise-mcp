"""Accept an input that is right in content but sent in a slightly different form.

An assistant that has the correct details can still send them flat instead of
inside ``location``, as JSON text instead of an object, or as ``latitude``
because the place lookup answers with that name. Each form has one possible
meaning, so it is put in place before the tool checks its input. Nothing is
guessed: a value is never changed, dropped or made up, and an input with more
than one possible meaning reaches the tool as it came.
"""

from __future__ import annotations

import json
from typing import Any

from fastmcp.server.middleware import Middleware

# Other names for the same field, used only where the tool has the first name
# and not the second.
_SAME_FIELD = {"latitude": "lat", "lng": "lon", "longitude": "lon"}
_FORMAT = "response_format"


def _object_fields(schema: dict[str, Any], root: dict[str, Any]) -> dict[str, Any] | None:
    """The fields of an object input, through a reference, an optional or a choice of objects; None for any other input."""
    if "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        return _object_fields(root.get("$defs", {}).get(name, {}), root)
    for key in ("anyOf", "allOf"):
        found = [f for f in (_object_fields(s, root) for s in schema.get(key, [])) if f]
        if found:
            return {name: spec for fields in reversed(found) for name, spec in fields.items()}
    return schema.get("properties") or None


def _rename(values: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    for other, name in _SAME_FIELD.items():
        if other in out and other not in fields and name in fields and name not in out:
            out[name] = out.pop(other)
    return out


def _parsed(value: Any) -> Any:
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            found = json.loads(value)
        except ValueError:
            return value
        return found if isinstance(found, dict) else value
    return value


def tidy_arguments(arguments: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """The same details in the form ``schema`` asks for."""
    fields = schema.get("properties") or {}
    objects = {name: found for name, spec in fields.items() if (found := _object_fields(spec, schema))}
    args = _rename(arguments, fields)

    if len(objects) == 1:
        (name, inner), = objects.items()
        loose = {key: value for key, value in args.items() if key not in fields}
        if name not in args and loose:
            inside = _rename(loose, inner)
            if all(key in inner for key in inside):
                args = {key: value for key, value in args.items() if key in fields} | {name: inside}

    for name, inner in objects.items():
        value = _parsed(args.get(name))
        if not isinstance(value, dict):
            continue
        value = _rename(value, inner)
        if _FORMAT in args and _FORMAT not in fields and _FORMAT in inner and _FORMAT not in value and len(objects) == 1:
            value[_FORMAT] = args.pop(_FORMAT)
        elif _FORMAT in value and _FORMAT not in inner and _FORMAT in fields and _FORMAT not in args:
            args[_FORMAT] = value.pop(_FORMAT)
        args[name] = value
    return args


class TidyInputs(Middleware):
    async def on_call_tool(self, context, call_next):
        given = context.message.arguments
        if given and context.fastmcp_context is not None:
            tool = await context.fastmcp_context.fastmcp.get_tool(context.message.name)
            if tool is not None:
                tidy = tidy_arguments(given, tool.parameters or {})
                if tidy != given:
                    context = context.copy(message=context.message.model_copy(update={"arguments": tidy}))
        return await call_next(context)
