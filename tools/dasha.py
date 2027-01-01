"""Vimshottari and alternative Dasha systems (timing)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastmcp import Context, FastMCP
from pydantic import Field


import mcp.types as mcp_types

from client import get_client
from models import BirthData, ResponseFormat, TimedBirthData
from readable import year_first
from runtime import (
    compact_description,
    ensure_fits,
    tool_guard,
    format_tool_result,
    invalid_params,
    require_api_key,
    structured_markdown,
)


def _slim_dasha(payload: dict[str, Any], *, keep_levels: int = 0) -> dict[str, Any]:
    """
    Drop per-period bulk from the tree: the generic per-planet essay
    (modern_summary, identical for every period of the same planet) and the
    Julian-day pair, which duplicates the calendar dates. The current-period
    interpretation block keeps its essays, so nothing interpretive is lost
    and markdown output never points at text it does not show. Cuts a
    three-level tree from ~1.3 MB to about 100 KB.
    """
    def walk(periods: Any, depth: int) -> Any:
        if not isinstance(periods, list):
            return periods
        out = []
        for p in periods:
            if not isinstance(p, dict):
                out.append(p); continue
            q = {k: v for k, v in p.items() if k not in ("start_jd", "end_jd")}
            if depth > keep_levels:
                q.pop("modern_summary", None)
            if "sub" in q:
                q["sub"] = walk(q["sub"], depth + 1)
            out.append(q)
        return out
    data = payload.get("data") if isinstance(payload.get("data"), dict) else None
    if data is None or not isinstance(data.get("periods"), list):
        return payload
    slim = dict(payload); slim["data"] = dict(data)
    slim["data"]["periods"] = walk(data["periods"], 1)
    return slim


def _dmy(text: Any) -> date | None:
    try:
        d, m, y = (int(x) for x in str(text).split("/"))
        return date(y, m, d)
    except (TypeError, ValueError):
        return None


def _one_cycle(payload: dict[str, Any], birth_day: str) -> dict[str, Any]:
    """Keep the Mahadashas that start in the 120 years after birth (one full
    Vimshottari cycle). The API runs a second cycle, to the year 2200 and past,
    which no reader needs and which doubles the answer."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else None
    try:
        born = date.fromisoformat(str(birth_day)[:10])
    except ValueError:
        return payload
    if data is None or not isinstance(data.get("periods"), list):
        return payload
    try:
        cutoff = born.replace(year=born.year + 120)
    except ValueError:  # 29 February
        cutoff = born.replace(year=born.year + 120, day=28)
    kept = [p for p in data["periods"] if not isinstance(p, dict) or (_dmy(p.get("start_date")) or cutoff) < cutoff]
    if len(kept) == len(data["periods"]):
        return payload
    slim = dict(payload); slim["data"] = dict(data)
    slim["data"]["periods"] = kept
    return slim


# Levels 3-5 asked for without dates get this many days from today, so the
# answer fits in one chat tool result (measured on a real five-level tree:
# 20 years of level 3 is ~32 KB of JSON, 5 years of level 4 ~71 KB,
# 6 months of level 5 ~85 KB; the whole level-5 timeline is ~30 MB).
DEFAULT_SPAN_DAYS = {3: 20 * 365, 4: 5 * 365, 5: 182}
_SPAN_WORDS = {3: "20 years", 4: "5 years", 5: "6 months"}


def _shift(day: str, days: int) -> str:
    """``day`` (YYYY-MM-DD) moved by ``days``, held inside the calendar's range."""
    try:
        return (date.fromisoformat(day) + timedelta(days=days)).isoformat()
    except OverflowError:
        return (date.max if days > 0 else date.min).isoformat()
    except ValueError:
        return day  # not a real day: the API names the problem


def default_range(
    levels: int, from_date: str | None, to_date: str | None, today: date | None = None
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """The dates to send, and a note when the server chose them.

    Levels 1-2 and calls that give both dates are sent as asked. Levels 3-5
    with one date or none get the other end(s) from DEFAULT_SPAN_DAYS,
    starting today (UTC) when no date is given.
    """
    if levels < 3 or (from_date is not None and to_date is not None):
        return from_date, to_date, None
    span = DEFAULT_SPAN_DAYS[levels]
    if from_date is None and to_date is None:
        from_date = (today or datetime.now(timezone.utc).date()).isoformat()
    if to_date is None:
        to_date = _shift(from_date, span)
    else:
        from_date = _shift(to_date, -span)
    note = {
        "from_date": from_date,
        "to_date": to_date,
        "note": (
            f"Levels {levels} without both dates covers {_SPAN_WORDS[levels]}, so the answer "
            "fits in a chat. Every period running in these dates is complete. For other "
            "years, call again with from_date and to_date."
        ),
    }
    return from_date, to_date, note


def _narrow_hint(levels: int) -> str:
    return (
        "Ask for fewer levels, or a shorter from_date/to_date range (at level "
        f"{levels}, about {_SPAN_WORDS.get(levels, '20 years')} fits)."
    )


def _with_range_note(payload: dict[str, Any], note: dict[str, Any] | None) -> dict[str, Any]:
    if note is None or not isinstance(payload.get("data"), dict):
        return payload
    out = dict(payload)
    out["data"] = {"date_range": note, **payload["data"]}
    return out


def _tree_lines(periods: list[Any], depth: int, lines: list[str], running: tuple[Any, ...] = ()) -> None:
    """Every period at every level, one line each, indented by level, with its outlook where the API gives one.

    ``running`` holds the periods of today, one per level, as (planet, start date).
    """
    for block in periods:
        if not isinstance(block, dict):
            continue
        label = block.get("planet") or block.get("lord") or block.get("name", "—")
        start = year_first(block.get("start") or block.get("start_date") or "")
        end = year_first(block.get("end") or block.get("end_date") or "")
        now = depth < len(running) and (label, block.get("start_date")) == running[depth]
        about = f", {block['outlook']}" if isinstance(block.get("outlook"), str) else ""
        about += " (running now)" if now else ""
        if depth == 0:
            extra = []
            bal = block.get("balance_years", block.get("balance") or block.get("balance_at_birth"))
            if isinstance(bal, float):
                bal = f"{bal:.2f}"
            if bal not in (None, ""):
                extra.append(f"balance at birth: {bal} years")
            if block.get("dasha_start_date"):
                extra.append(f"Mahadasha began {year_first(block['dasha_start_date'])}")
            lines.append(f"- **{label}** — {start} → {end}{about}" + (f" ({'; '.join(extra)})" if extra else ""))
        else:
            lines.append(f"{'  ' * depth}- {label}: {start} → {end}{about}")
        children = block.get("antar") or block.get("children") or block.get("sub_periods") or block.get("sub")
        if isinstance(children, list):
            _tree_lines(children, depth + 1, lines, running if now else ())


def _dasha_tree_md(data: dict[str, Any]) -> str:
    # Upstream wraps the result in {success, message, data}; render the inner object.
    if isinstance(data.get("data"), dict) and "periods" in data["data"]:
        data = data["data"]
    periods = data.get("periods") or data.get("dasha") or data.get("vimshottari")
    lines = ["## Vimshottari Dasha", ""]
    if data.get("birth_time_provided") is False:
        lines += ["**No birth time was given**, so the Moon at sunrise was used. The dates can be off by months or even years.", ""]
    # What most people ask about comes first: the periods of today, in full.
    interp = data.get("interpretation")
    current = [interp.get(k) for k in ("current_mahadasha", "current_antardasha")] if isinstance(interp, dict) else []
    # Without a birth time the dates are too rough to say which period runs today.
    current = [] if data.get("birth_time_provided") is False else current
    running = tuple((c.get("planet"), c.get("start_date")) if isinstance(c, dict) else None for c in current)
    if interp and isinstance(interp, dict):
        lines += [structured_markdown("Current periods", interp), ""]
    rng = data.get("date_range")
    if isinstance(rng, dict):
        lines.append(f"Periods from {rng.get('from_date')} to {rng.get('to_date')}. {rng.get('note', '')}".rstrip())
        lines.append("")
    if isinstance(periods, list):
        lines += ["## All periods", ""]
        if any(isinstance(p, dict) and p.get("outlook") for p in periods):
            lines += ["The word after the dates is the outlook of the period for this chart: good, mixed or slow.", ""]
        _tree_lines(periods, 0, lines, running)
        lines.append("")
    extras = {
        k: v for k, v in data.items()
        if k not in ("periods", "dasha", "vimshottari", "interpretation", "date_range", "birth_time_provided")
    }
    if extras:
        lines.append(structured_markdown("Details", extras))
    return "\n".join(lines)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="asterwise_get_dasha",
        title="Vimshottari Dasha",
        description=compact_description("asterwise_get_dasha", "Computes Vimshottari Dasha from birth data and returns hierarchical period trees plus current Maha/Antar interpretation blocks.\n\nSECTION: WHAT THIS TOOL COVERS\nComputes the classical Vimshottari timeline from the Moon's birth nakshatra: Mahadasha and nested sub-periods up to the depth set by levels, with Julian and calendar boundaries and optional modern summaries. It returns data.periods[] and data.interpretation for the active periods. It does not compute Char Dasha, Yogini Dasha, Ashtottari, or transit correlations; use the dedicated tools for those systems. The first Mahadasha row starts at birth and lasts the balance; its sub-periods are the remaining tail of the full Mahadasha, which began before birth, so the period running at birth is usually not the Mahadasha lord's own. That row also carries dasha_start_date (DD/MM/YYYY) and balance_years.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — establishes chart and Moon context before interpreting Dasha lords.\nAFTER: asterwise_get_dasha_transits — correlates active Dasha lords with transits for the same birth data.\n\nSECTION: INPUT CONTRACT\nlevels (int, default 2, max 5): tree depth — 1 = Mahadasha only; 2 adds Antardasha; 3 Pratyantar; 4 Sookshma; 5 Prana (much larger payload). from_date / to_date (string, optional — YYYY-MM-DD, UTC, inclusive): return only the periods running in that range, at every level. Levels 3-5 without both dates cover a set span so the answer fits in a chat: level 3 20 years, level 4 5 years, level 5 6 months, from today (or from the one date given); data.date_range then says which dates were used. Pass both dates for other years. data.interpretation still describes today's periods. Response dates in periods[] use DD/MM/YYYY, not ISO. BirthData fields follow the global contract (date YYYY-MM-DD, time HH:MM). Unknown birth time: omit time (a sunrise chart is cast and birth_time_provided=false); time='00:00' is read as midnight, not as an unknown time.\n\nSECTION: OUTPUT CONTRACT\ndata.periods[] — array of Mahadasha objects (levels 1-2 with no dates: the Mahadashas that start in the 120 years after birth, one full cycle):\n  planet (string)\n  start_date (string — DD/MM/YYYY, not ISO)\n  end_date (string — DD/MM/YYYY)\n  dasha_start_date (string — DD/MM/YYYY, first row only: when the full Mahadasha began, before birth)\n  balance_years (float — first row only: years of that Mahadasha left at birth)\n  sub[] — array of Antardasha objects with the same shape; sub=null at deepest level\n  (The per-period planet essays and Julian-day pairs from the REST API are omitted here to keep the tree small; the current-period essays are in data.interpretation.)\ndata.date_range (only when levels 3-5 came without both dates): from_date, to_date, note\ndata.interpretation.current_mahadasha:\n  planet (string)\n  start_date (string)\n  end_date (string)\n  duration_years (float)\n  modern_summary (string or null)\n  favorable_conditions[] (string array)\n  favorable_results[] (string array)\n  unfavorable_conditions[] (string array)\n  unfavorable_results[] (string array)\n  timing_note (string)\ndata.interpretation.current_antardasha — same fields as current_mahadasha plus mahadasha_planet (string)\ndata.birth_time_provided (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE (~100ms at levels=1, ~1500ms at levels=5)\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — levels < 1 or levels > 5 → MCP INVALID_PARAMS\n  — from_date or to_date not YYYY-MM-DD (schema pattern) → MCP INVALID_PARAMS\n  — the answer would be over 140,000 characters (a long range at level 4-5) → MCP INVALID_PARAMS naming the size; ask again with a shorter range\n\nINVALID_PARAMS (upstream):\n  — to_date before from_date, or an impossible date such as 2026-02-30 → MCP INVALID_PARAMS\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Period start_date/end_date strings are DD/MM/YYYY; do not parse as ISO.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_char_dasha — classical sign-based periods with ISO dates on periods[], not planet-based Vimshottari.\nasterwise_get_yogini_dasha — 36-year eight-Yogini cycle with data.periods.root[], not Vimshottari.\nasterwise_get_ashtottari_dasha — 108-year alternative tree with data.periods.root[] and same levels semantics as this tool."),
        annotations=mcp_types.ToolAnnotations(
            title="Vimshottari Dasha",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_dasha(
        ctx: Context,
        birth: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        levels: int = 2,
        from_date: Optional[str] = Field(
            default=None,
            pattern=r"^\d{4}-\d{2}-\d{2}$",
            description="YYYY-MM-DD (UTC). Only periods still running on or after this day.",
        ),
        to_date: Optional[str] = Field(
            default=None,
            pattern=r"^\d{4}-\d{2}-\d{2}$",
            description="YYYY-MM-DD (UTC, inclusive). Only periods that have started by the end of this day.",
        ),
    ) -> str:
        """Vimshottari Dasha up to five levels (default 2: Mahadasha + Antardasha)."""
        async with tool_guard("asterwise_get_dasha"):
            if levels < 1 or levels > 5:
                invalid_params("levels must be between 1 and 5 inclusive.")
            api_key = await require_api_key(ctx)
            body = {**birth.to_api_dict(), "levels": levels}
            from_date, to_date, note = default_range(levels, from_date, to_date)
            if from_date is not None:
                body["from_date"] = from_date
            if to_date is not None:
                body["to_date"] = to_date
            data = await get_client().post("/v1/astro/dasha", api_key, body, timeout=25.0)
            if levels < 3 and from_date is None and to_date is None:
                data = _one_cycle(data, birth.date)
            return ensure_fits(
                format_tool_result(_with_range_note(_slim_dasha(data), note), response_format, _dasha_tree_md),
                _narrow_hint(levels),
            )
    @mcp.tool(
        name="asterwise_get_dasha_transits",
        title="Dasha Transits",
        description=compact_description("asterwise_get_dasha_transits", "Combines active Vimshottari lords with transits on one date and returns scored correlations plus transit longitudes and houses from Moon and Lagna.\n\nSECTION: WHAT THIS TOOL COVERS\nBuilds a snapshot for one date (today unless target_date is given): active Mahadasha, Antardasha, and Pratyantar; transiting planet positions; pairwise dasha–transit correlations with scores; and a filtered list of stronger correlations. Aspects are cast by the transiting planet (BPHS Ch.26). It does not return full Dasha trees (use asterwise_get_dasha), ingress calendars (asterwise_get_transits), or standalone Gochar without Dasha context (asterwise_get_gochar).\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — same birth data should be understood before interpreting houses and lords.\nAFTER: asterwise_get_gochar — optional broader transit snapshot without dasha scoring.\n\nSECTION: INPUT CONTRACT\ntarget_date (string, optional — YYYY-MM-DD): date to analyse; defaults to today. target_time (string, optional — HH:MM, default 12:00) and target_timezone (IANA, optional — default Asia/Kolkata) set the instant on that date. All parameters are otherwise defined in the tool schema. BirthData follows the global contract. Birth time is required: this tool has no sunrise fallback. time='00:00' is read as midnight, not as an unknown time.\n\nSECTION: OUTPUT CONTRACT\ndata.target_date (string — YYYY-MM-DD, the date analysed)\ndata.active_dasha:\n  start_date (string)\n  end_date (string)\n  maha — { planet (string), start_date (string), end_date (string) }\n  antar — { planet (string), start_date (string), end_date (string) }\n  pratyantar — { planet (string), start_date (string), end_date (string) }\ndata.transit_positions{} — keyed by planet name:\n  rashi_index (int)\n  rashi (string)\n  is_retrograde (bool)\n  house_from_moon (int)\n  house_from_lagna (int)\ndata.correlations[] — each object:\n  dasha_level (string)\n  dasha_lord (string)\n  transit_planet (string)\n  aspect_type (string — conjunction | opposition | trine | square | special)\n  aspect_house (int — natal lord's sign counted from the transiting planet)\n  drishti (string or null — e.g. '3rd'; null for conjunction)\n  score (int — 1=mild, 2=moderate, 3=high)\n  natal_rashi (string)\n  transit_rashi (string)\n  is_retrograde (bool)\n  significance (string)\ndata.periods_of_significance[] — same shape as correlations[] filtered to score ≥ 2\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — target_date not YYYY-MM-DD or target_time not HH:MM (schema pattern) → MCP INVALID_PARAMS\n\nINVALID_PARAMS (upstream):\n  — Invalid target_date/target_time combination → upstream validation error, surfaces as MCP INTERNAL_ERROR.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Without target_date the snapshot is for today; pass target_date for past or future days (e.g. tomorrow, a week view).\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_gochar — full nine-planet Gochar with AVK and vedha fields, without dasha–transit correlation scores.\nasterwise_get_transits — ingress and station lists over a chosen range, not today's dasha snapshot.\nasterwise_get_dasha — full Vimshottari tree without transit overlay."),
        annotations=mcp_types.ToolAnnotations(
            title="Dasha Transits",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_dasha_transits(
        ctx: Context,
        birth: TimedBirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        target_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        target_time: Optional[str] = Field(
            default=None,
            pattern=r"^\d{2}:\d{2}$",
            description="HH:MM on target_date. Defaults to 12:00.",
        ),
        target_timezone: Optional[str] = Field(
            default=None,
            description="IANA zone for target_date and target_time. Defaults to Asia/Kolkata.",
        ),
    ) -> str:
        """Dasha-period transits."""
        async with tool_guard("asterwise_get_dasha_transits"):
            api_key = await require_api_key(ctx)
            body = birth.to_api_dict()
            # Each is optional upstream: no date means today.
            for key, value in (
                ("target_date", target_date),
                ("target_time", target_time),
                ("target_timezone", target_timezone),
            ):
                if value is not None:
                    body[key] = value
            data = await get_client().post(
                "/v1/astro/dasha-transits", api_key, body,
                timeout=20.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Dasha transits", d),
            )
    @mcp.tool(
        name="asterwise_get_char_dasha",
        title="Char Dasha",
        description=compact_description("asterwise_get_char_dasha", "Computes Char Dasha from birth data and returns sign lords as period rulers with ISO-dated Maha and Antar sequences plus karaka mappings.\n\nSECTION: WHAT THIS TOOL COVERS\nUses the classical system where rashis (not grahas) rule time periods, including Atmakaraka, eight karakas, current Maha/Antar labels in Sanskrit signs, and a period array with nested antardashas. Method: K.N. Rao, as in his own dated case notes: sequence from the Lagna, forward if the 9th sign is savya, else backward; years = signs to the lord minus one, 12 when the lord is in the sign, with no year added or taken off for an exalted or debilitated lord (some software adds or subtracts one). Scorpio and Aquarius count to the co-lord outside the sign, or with both outside to the one with more planets, then the one further advanced in its sign. It does not return Vimshottari (asterwise_get_dasha), Yogini, or Ashtottari timelines.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — contextualises the chart before interpreting sign-based lords.\nAFTER: asterwise_get_dasha — optional Vimshottari cross-check for the same native.\n\nSECTION: INPUT CONTRACT\ncycles (optional int 1–3, default 1): every further cycle repeats the first cycle's signs, order and years (K.N. Rao). Period start_date and end_date in data.periods[] are YYYY-MM-DD (ISO), unlike asterwise_get_dasha which uses DD/MM/YYYY in its tree. All other parameters follow the BirthData global contract.\n\nSECTION: OUTPUT CONTRACT\ndata.atmakaraka (string — planet name)\ndata.start_rashi (string — Sanskrit rashi name)\ndata.start_rashi_index (int)\ndata.karakas{} — object mapping classical karaka keys to planet names\ndata.current_mahadasha (string — Sanskrit rashi name, e.g. 'Mithuna')\ndata.current_antardasha (string — Sanskrit rashi name)\ndata.periods[] — Mahadasha objects:\n  rashi (string)\n  rashi_index (int)\n  years (int — K.N. Rao: signs to the lord minus one, 12 when the lord is in the sign, no exaltation/debilitation adjustment; 1–12; every cycle repeats the first cycle's years)\n  start_date (string — YYYY-MM-DD ISO)\n  end_date (string — YYYY-MM-DD ISO)\n  antardashas[] — same shape as one level (no further nesting); K.N. Rao order: forward or backward by the 9th sign from the mahadasha sign, starting with the next sign, the mahadasha sign's own antardasha last; each lasts as many months as the mahadasha has years\n  (Dates: a year is 365.2425 days from the birth moment, as in K.N. Rao's case notes, so periods start within a day of the birthday.)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — cycles outside 1..3 → MCP INVALID_PARAMS\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Period years are 1–12; software that adds or subtracts one for exalted or debilitated lords can differ by a year.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dasha — Vimshottari planet lords with DD/MM/YYYY in periods[], not sign-based Char Dasha.\nasterwise_get_yogini_dasha — eight Yoginis and data.periods.root[], not classical signs."),
        annotations=mcp_types.ToolAnnotations(
            title="Char Dasha",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_char_dasha(
        ctx: Context,
        birth: TimedBirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        cycles: int | None = None,
    ) -> str:
        """Char Dasha."""
        async with tool_guard("asterwise_get_char_dasha"):
            if cycles is not None and not 1 <= cycles <= 3:
                invalid_params("cycles must be 1, 2 or 3, or omitted for one cycle.")
            api_key = await require_api_key(ctx)
            body = birth.to_api_dict()
            if cycles is not None:
                body["cycles"] = cycles
            data = await get_client().post("/v1/astro/char-dasha", api_key, body,
                timeout=20.0)
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Char Dasha", d),
            )
    @mcp.tool(
        name="asterwise_get_yogini_dasha",
        title="Yogini Dasha",
        description=compact_description("asterwise_get_yogini_dasha", "Computes the eight-Yogini, 36-year Yogini Dasha cycle with two-level period trees and DD/MM/YYYY boundaries from birth data.\n\nSECTION: WHAT THIS TOOL COVERS\nReturns Mahadasha rows under data.periods.root[] (not data.periods[]), each with Yogini name, ruling planet, Julian and calendar dates, and sub-periods for Antar only (two levels total). The eight Yoginis map to year-lengths 1–8 summing to 36 years per cycle; the timeline runs from birth through three full cycles (past age 108). Antardashas are proportional (MD years × AD years / 36). The first row carries dasha_start_date and balance_years. It does not validate or refuse charts outside classical Yogini applicability; it does not output Vimshottari or Char Dasha.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — establishes birth context for interpreting Yogini lords.\nAFTER: asterwise_get_dasha — optional Vimshottari comparison for the same native.\n\nSECTION: INPUT CONTRACT\nTree lives at data.periods.root[] — agents must not expect a top-level data.periods array. Calendar strings in periods use DD/MM/YYYY. BirthData follows the global contract.\n\nSECTION: OUTPUT CONTRACT\ndata.periods.root[] — array of Mahadasha objects:\n  yogini (string — e.g. 'Pingala')\n  planet (string — ruling planet)\n  start_jd (float)\n  end_jd (float)\n  start_date (string — DD/MM/YYYY)\n  end_date (string — DD/MM/YYYY)\n  dasha_start_date (string — DD/MM/YYYY, first row only: when that Mahadasha began, before birth)\n  balance_years (float — first row only: years of that Mahadasha left at birth)\n  sub[] — Antardasha objects with the same fields (max two levels total)\ndata.birth_time_provided (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Root key is data.periods.root, not data.periods.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dasha — Vimshottari planet periods with data.periods[] and optional levels 1–5, not Yogini names.\nasterwise_get_ashtottari_dasha — 108-year system with data.periods.root[] but planet-based rows, not Yoginis."),
        annotations=mcp_types.ToolAnnotations(
            title="Yogini Dasha",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_yogini_dasha(
        ctx: Context,
        birth: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Yogini Dasha."""
        async with tool_guard("asterwise_get_yogini_dasha"):
            api_key = await require_api_key(ctx)
            data = await get_client().post("/v1/astro/yogini", api_key, birth.to_api_dict(),
                timeout=20.0)
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Yogini Dasha", d),
            )
    @mcp.tool(
        name="asterwise_get_ashtottari_dasha",
        title="Ashtottari Dasha",
        description=compact_description("asterwise_get_ashtottari_dasha", "Computes the Ashtottari Dasha tree (108-year cycle) with configurable depth, levels 1–5. The timeline continues into the next cycle until it reaches at least age 120 (usually 9–11 mahadashas); periods are under data.periods.root with DD/MM/YYYY dates.\n\nSECTION: WHAT THIS TOOL COVERS\nProvides the Ashtottari planetary sequence (eight grahas, Ketu excluded) with the same levels semantics as Vimshottari: deeper levels nest sub-periods in sub[]. Applies only when Rahu is in a Kendra/Trikona from the Lagna lord's sign and not in the Lagna (BPHS Ch.46 v.17); otherwise the response is {applicable: false, reason, niyama} with no periods. data.niyama also reports the other classical rule (v.23: day birth in Krishna paksha or night birth in Shukla paksha), which is not applied; the reason says when only that rule holds. Starting lord and balance use the BPHS nakshatra groups from Ardra with the balance spread over the whole group. It is not Vimshottari, Yogini, or Char Dasha.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — chart context before choosing between Ashtottari and Vimshottari.\nAFTER: asterwise_get_dasha — optional Vimshottari comparison.\n\nSECTION: INPUT CONTRACT\nlevels: same as asterwise_get_dasha (1–5, default 2), enforced locally before the API call. from_date / to_date: same as asterwise_get_dasha, with the same spans for levels 3-5 without both dates (data.date_range says which dates were used). Periods use data.periods.root[], not data.periods[]. Dates in periods are DD/MM/YYYY.\n\nSECTION: OUTPUT CONTRACT\ndata.periods.root[] — Mahadasha objects:\n  planet (string)\n  start_jd (float)\n  end_jd (float)\n  start_date (string — DD/MM/YYYY)\n  end_date (string — DD/MM/YYYY)\n  dasha_start_date (string — DD/MM/YYYY, first row only: when that Mahadasha began, before birth)\n  balance_years (float — first row only: years of that Mahadasha left at birth)\n  sub[] — Antardasha objects, same shape, nested per levels\ndata.niyama — rahu_condition (bool — v.17, the rule applied), paksha_condition (bool or null — v.23; null when the birth time is unknown or the Sun does not rise or set at the place), birth_period ('day', 'night' or null), paksha ('shukla' or 'krishna')\ndata.birth_time_provided (bool)\nWhen Ashtottari does not apply, data is instead { applicable (bool — false), reason (string), niyama, birth_time_provided (bool) } with no periods.\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE (timing scales with levels similarly to asterwise_get_dasha)\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — levels < 1 or levels > 5 → MCP INVALID_PARAMS\n  — from_date or to_date not YYYY-MM-DD (schema pattern) → MCP INVALID_PARAMS\n  — the answer would be over 140,000 characters → MCP INVALID_PARAMS naming the size; ask again with a shorter range\n\nINVALID_PARAMS (upstream):\n  — to_date before from_date, or an impossible date → MCP INVALID_PARAMS\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Non-applicable charts return applicable=false and a reason instead of periods.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dasha — standard 120-year Vimshottari with data.periods[], not Ashtottari or data.periods.root[].\nasterwise_get_yogini_dasha — 36-year Yogini cycle with yogini names on each row."),
        annotations=mcp_types.ToolAnnotations(
            title="Ashtottari Dasha",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_ashtottari_dasha(
        ctx: Context,
        birth: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        levels: int = 2,
        from_date: Optional[str] = Field(
            default=None,
            pattern=r"^\d{4}-\d{2}-\d{2}$",
            description="YYYY-MM-DD (UTC). Only periods still running on or after this day.",
        ),
        to_date: Optional[str] = Field(
            default=None,
            pattern=r"^\d{4}-\d{2}-\d{2}$",
            description="YYYY-MM-DD (UTC, inclusive). Only periods that have started by the end of this day.",
        ),
    ) -> str:
        """Ashtottari Dasha."""
        async with tool_guard("asterwise_get_ashtottari_dasha"):
            if levels < 1 or levels > 5:
                invalid_params("levels must be between 1 and 5 inclusive.")
            api_key = await require_api_key(ctx)
            body = {**birth.to_api_dict(), "levels": levels}
            from_date, to_date, note = default_range(levels, from_date, to_date)
            if from_date is not None:
                body["from_date"] = from_date
            if to_date is not None:
                body["to_date"] = to_date
            data = await get_client().post(
                "/v1/astro/ashtottari", api_key, body, timeout=20.0
            )
            return ensure_fits(
                format_tool_result(
                    _with_range_note(data, note),
                    response_format,
                    lambda d: structured_markdown("Ashtottari Dasha", d),
                ),
                _narrow_hint(levels),
            )