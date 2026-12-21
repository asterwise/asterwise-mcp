"""Horoscope, Gochar, and transit analysis."""

from __future__ import annotations

from typing import Literal, Optional

from fastmcp import Context, FastMCP


import mcp.types as mcp_types
from pydantic import Field

from client import get_client, safe_segment
from models import BirthData, HoroscopePeriod, ResponseFormat, TimedBirthData
from runtime import (
    compact_description,
    tool_guard,
    format_tool_result,
    require_api_key,
    structured_markdown,
)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="asterwise_get_horoscope",
        title="Moon Sign Horoscope",
        description=compact_description("asterwise_get_horoscope", "Fetches an AI-synthesised Moon-sign horoscope for a chosen horizon and returns structured guidance fields plus metadata about the model and period.\n\nSECTION: WHAT THIS TOOL COVERS\nCalls the upstream horoscope service for a lunar sign (English or Sanskrit input accepted; response normalises moon_sign to lowercase English) and a period of daily, weekly, monthly, or yearly. It returns narrative and checklist-style content for life areas, remedy, and timing flavour text. It does not compute a personal natal chart, divisional charts, or dasha — only sign-level transit-flavoured copy tied to the requested horizon.\n\nSECTION: WORKFLOW\nBEFORE: None — this tool is standalone.\nAFTER: asterwise_get_natal_chart — if the user needs a personalised chart beyond sign-general copy.\n\nSECTION: INPUT CONTRACT\nperiod is constrained to the tool schema enum (daily, weekly, monthly, yearly). moon_sign accepts Sanskrit (Tula, Vrishchika, Karka, Simha, Kanya, Dhanu, Makara, Kumbha, Meena, Mesha, Vrishabha, Mithuna) or English (Libra, Scorpio, Cancer, Leo, Virgo, Sagittarius, Capricorn, Aquarius, Pisces, Aries, Taurus, Gemini); resolution is upstream. response_format selects JSON vs markdown rendering only.\n\nSECTION: OUTPUT CONTRACT\ndata.content:\n  do[] (string array)\n  body (string)\n  love (string)\n  avoid[] (string array)\n  money (string)\n  career (string)\n  remedy (string)\n  headline (string)\n  narrative (string)\n  open_loop (string)\ndata.model_used (string — AI model version label)\ndata.generated_at (string — ISO UTC)\ndata.period_key (string — YYYY-MM-DD for daily; identifier for other horizons)\ndata.horizon (string — 'daily', 'weekly', 'monthly', or 'yearly')\ndata.moon_sign (string — lowercase English, e.g. 'libra')\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — Invalid period enum or other Pydantic field violations on the tool schema → MCP INVALID_PARAMS\n\nINVALID_PARAMS (upstream):\n  — Unknown or unsupported moon_sign → 422 with the allowed English names, surfaces as MCP INTERNAL_ERROR with the API message.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Sign-level content only; not a substitute for birth-chart analysis.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_natal_chart — full personalised sidereal chart from birth data, not Moon-sign editorial copy.\nasterwise_get_gochar — nine-planet transit snapshot vs natal chart for today, not AI horoscope prose."),
        annotations=mcp_types.ToolAnnotations(
            title="Moon Sign Horoscope",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_horoscope(
        ctx: Context,
        moon_sign: str,
        period: HoroscopePeriod,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Moon-sign horoscope by period."""
        async with tool_guard("asterwise_get_horoscope"):
            api_key = await require_api_key(ctx)
            path = (
                f"/v1/horoscope/{safe_segment(period.value)}/"
                f"{safe_segment(moon_sign.lower())}"
            )
            data = await get_client().get(path, api_key, timeout=10.0)
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown(f"Horoscope ({period.value}, {moon_sign})", d),
            )
    @mcp.tool(
        name="asterwise_get_western_horoscope",
        title="Western Horoscope",
        description=compact_description("asterwise_get_western_horoscope", "Fetches an AI-synthesised Western sun-sign horoscope for a chosen horizon and returns structured guidance fields plus metadata about the model and period.\n\nSECTION: WHAT THIS TOOL COVERS\nCalls the upstream western horoscope service for a tropical sun sign and a period of daily, weekly, monthly, or yearly. Uses the tropical zodiac (not sidereal). Content is grounded in current sky aspects, slow planet positions, and the solar season — not Vedic transit rules. It does not compute a personal natal chart, divisional charts, or dasha — only sign-level tropical transit-flavoured copy tied to the requested horizon. No remedy field — Western tradition has no planetary remedy system.\n\nSECTION: WORKFLOW\nBEFORE: None — this tool is standalone.\nAFTER: asterwise_get_western_natal — if the user needs a personalised tropical chart beyond sign-general copy.\n\nSECTION: INPUT CONTRACT\nperiod is constrained to the tool schema enum (daily, weekly, monthly, yearly). sun_sign accepts English zodiac names only (Aries, Taurus, Gemini, Cancer, Leo, Virgo, Libra, Scorpio, Sagittarius, Capricorn, Aquarius, Pisces). No Sanskrit aliases — this is Western astrology. response_format selects JSON vs markdown rendering only.\n\nSECTION: OUTPUT CONTRACT\ndata.content:\n  headline (string)\n  narrative (string)\n  love (string)\n  career (string)\n  money (string)\n  body (string)\n  power_window (string)\n  caution_window (string)\n  closing_message (string)\n  phases[] (monthly only — array of phase objects with phase_number, start_date, end_date, title, narrative)\n  year_theme (string — yearly only)\n  chapters[] (yearly only — array of chapter objects with chapter_number, start_date, end_date, title, narrative)\n  auspicious_months[] (yearly only — string array of month names)\n  landmark_dates[] (yearly only — array of {date, event} objects)\ndata.model_used (string — AI model version label)\ndata.generated_at (string — ISO UTC)\ndata.period_key (string — YYYY-MM-DD for daily; YYYY-W## for weekly; YYYY-MM for monthly; YYYY for yearly)\ndata.horizon (string — 'daily', 'weekly', 'monthly', or 'yearly')\ndata.sun_sign (string — lowercase English, e.g. 'aries')\ndata.zodiac_type (string — 'western')\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — Invalid period enum or other Pydantic field violations on the tool schema → MCP INVALID_PARAMS\n\nINVALID_PARAMS (upstream):\n  — Unknown or unsupported sun_sign → MCP INTERNAL_ERROR at the tool layer (upstream rejection).\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n  — Horoscope not yet generated for the current period → MCP INTERNAL_ERROR with status not_generated\n\nEdge cases:\n  — Sun-sign content only; not a substitute for birth-chart analysis.\n  — If a period's horoscope has not yet been generated by the cron, returns 404 upstream (surfaces as INTERNAL_ERROR).\n  — No remedy field in western horoscopes by design.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_horoscope — Vedic Moon-sign horoscope using sidereal zodiac, not Western tropical sun-sign.\nasterwise_get_western_natal — full personalised tropical chart from birth data, not sign-general editorial copy."),
        annotations=mcp_types.ToolAnnotations(
            title="Western Horoscope",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_western_horoscope(
        ctx: Context,
        sun_sign: str,
        period: HoroscopePeriod,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Western sun-sign horoscope by period."""
        async with tool_guard("asterwise_get_western_horoscope"):
            api_key = await require_api_key(ctx)
            path = (
                f"/v1/western/horoscope/{safe_segment(period.value)}/"
                f"{safe_segment(sun_sign.lower())}"
            )
            data = await get_client().get(path, api_key, timeout=10.0)
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown(
                    f"Western Horoscope ({period.value}, {sun_sign})", d
                ),
            )
    @mcp.tool(
        name="asterwise_get_gochar",
        title="Gochar",
        description=compact_description("asterwise_get_gochar", "Computes Gochar against the natal Moon and Lagna and returns per-planet transit longitudes, houses, AVK scores, vedha flags, and a roll-up summary.\n\nSECTION: WHAT THIS TOOL COVERS\nProduces a transit snapshot: natal Moon and ascendant signs, nine graha transit rows with nakshatra/pada, houses from Moon and Lagna, favourability flags, optional Ashtakavarga bindu (null for Rahu/Ketu), vedha state (Vedha follows Phaladeepika Adhyaya 26: no vedha between the Sun and Saturn, nor between the Moon and Mercury; Rahu and Ketu neither cast nor receive vedha), a final quality verdict with matching interpretation and themes (the house-only reading kept in house_rule_* fields), plus summary counts and sade sati / chandra ashtama flags. It does not list ingress events over a range (asterwise_get_transits), correlate with Vimshottari (asterwise_get_dasha_transits), or return Panchanga elements.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — anchors what \"natal\" means for the same birth record.\nAFTER: asterwise_get_dasha_transits — adds dasha-lord correlation for today.\n\nSECTION: INPUT CONTRACT\ntarget_date (string, optional — YYYY-MM-DD): date to compute transits for; defaults to today if omitted. BirthData follows the global contract. Birth time is required: this tool has no sunrise fallback. If the user doesn't know it, say so rather than guessing; never pass time='00:00' for unknown.\n\nSECTION: OUTPUT CONTRACT\ndata.natal:\n  moon_sign (string)\n  moon_sign_index (int)\n  ascendant_sign (string)\n  ascendant_sign_index (int)\ndata.target_date (string — YYYY-MM-DD, today)\ndata.transits[] — nine objects (Sun through Ketu):\n  planet (string)\n  transit_sign (string)\n  transit_sign_index (int)\n  transit_degree (float)\n  is_retrograde (bool)\n  nakshatra (string)\n  nakshatra_pada (int)\n  house_from_moon (int — 1–12)\n  house_from_lagna (int — 1–12)\n  is_favorable_from_moon (bool)\n  is_favorable_from_lagna (bool)\n  vedha_active (bool)\n  vedha_blocking_planet (string or null)\n  ashtakavarga_score (int or null — raw Bhinna Ashtakavarga bindus 0–8 for the transit sign; 5+ forces favourable even in the 6th, 8th or 12th (Phaladeepika 26.41), ≤3 unfavourable (23.11: loss, expense, fear), 4 leaves the house rule; null for Rahu and Ketu)\n  ashtakavarga_score_reduced (int or null — Trikona-reduced value, reference only)\n  bindu_override (bool — true when the bindus (5+ / 3 or fewer) decided favourability instead of the house)\n  favorable_reason (string — which rule decided is_favorable_from_moon, in words)\n  quality (string — final verdict 'favorable' or 'unfavorable'; always matches is_favorable_from_moon, bindu override included)\n  interpretation (string — agrees with quality: the classical house text, or favorable_reason when the bindus reverse the house rule)\n  themes[] (string array — house themes; empty when the bindus reverse the house rule)\n  house_rule_quality (string — the house from the Moon alone, before the bindu override)\n  house_rule_interpretation (string — classical text for the house alone)\n  house_rule_themes[] (string array — themes for the house alone)\ndata.summary:\n  favorable_count (int)\n  unfavorable_count (int)\n  vedha_blocked_count (int)\n  overall_score (int)\n  sade_sati_active (bool)\n  sade_sati_phase (string or null)\n  sade_sati_interpretation (object or null — populated when sade_sati_active is true; contains phase-specific prose for rising, peak, or setting phase of Sade Sati)\n  chandra_ashtama_active (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  — target_date must match YYYY-MM-DD when provided (Pydantic pattern on the tool schema) → MCP INVALID_PARAMS\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — ashtakavarga_score is null for Rahu and Ketu.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_transits — ingress and station tables for a chosen date window, not a single-day Gochar snapshot.\nasterwise_get_dasha_transits — scores how transits meet active dasha lords, not the full nine-planet Gochar row set."),
        annotations=mcp_types.ToolAnnotations(
            title="Gochar",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_gochar(
        ctx: Context,
        birth: TimedBirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        target_date: Optional[str] = Field(
            default=None,
            pattern=r"^\d{4}-\d{2}-\d{2}$",
        ),
    ) -> str:
        """Gochar from natal chart."""
        async with tool_guard("asterwise_get_gochar"):
            api_key = await require_api_key(ctx)
            body = birth.to_api_dict()
            if target_date is not None:
                body["target_date"] = target_date
            data = await get_client().post(
                "/v1/astro/gochar", api_key, body, timeout=10.0
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Gochar (transits)", d),
            )
    @mcp.tool(
        name="asterwise_get_transits",
        title="Transits",
        description=compact_description("asterwise_get_transits", "Lists, in date order, when each planet changes sign and when it turns retrograde or direct between two dates. Use for questions such as 'when does Saturn change sign?' or 'when is Mercury retrograde this year?'. No birth details are needed.\n\nSECTION: WHAT THIS TOOL COVERS\nAggregates ingress rows (with sankranti flag for Sun) and station rows with Julian day, UTC timestamps (date_iso, datetime_utc), and ecliptic longitude. Lahiri sidereal by default; ayanamsa='tropical' switches to the Western zodiac. The upstream API enforces ordering and a 3-year (1095-day) window; violations are not pre-checked in this MCP layer. It does not return today's full Gochar row (asterwise_get_gochar) or dasha-transit scores (asterwise_get_dasha_transits).\n\nSECTION: WORKFLOW\nBEFORE: None — no birth data or natal chart is needed.\nAFTER: asterwise_get_gochar — optional snapshot of transits against a natal chart.\n\nSECTION: INPUT CONTRACT\nfrom_date and to_date (YYYY-MM-DD), at most 3 years (1,095 days) apart. ayanamsa picks the zodiac: 'lahiri' (default), 'raman' or 'kp' for Vedic (sidereal) signs, or 'tropical' for Western signs (the Sun enters Aries at the March equinox). Retrograde and direct dates are the same in every zodiac; only the sign they fall in changes. birth is not needed; older clients may still send it, and its ayanamsa is used only when ayanamsa is not given.\n\nSECTION: OUTPUT CONTRACT\ndata.ingresses[] — each:\n  planet (string)\n  from_sign (int — 0–11)\n  to_sign (int — 0–11)\n  jd (float)\n  date_iso (string — UTC, ISO without offset)\n  datetime_utc (string — UTC with Z)\n  is_sankranti (bool — true for Sun ingresses only)\n  retrograde_ingress (bool)\n  from_sign_name, to_sign_name (string — e.g. Pisces, Aries)\n  zodiac (string — 'sidereal' or 'tropical'), ayanamsa (string)\ndata.stations[] — each:\n  planet (string)\n  station_type (string — 'retrograde' or 'direct')\n  jd (float)\n  date_iso (string — UTC, ISO without offset)\n  datetime_utc (string — UTC with Z)\n  longitude (float — in the requested zodiac)\n  sign (int 0–11), sign_name (string)\n  zodiac (string), ayanamsa (string)\ndata.zodiac, data.ayanamsa — echo of the zodiac used\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — range/order violations surface as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Exceeding the 3-year cap or bad date order fails upstream and is not turned into MCP INVALID_PARAMS here.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_gochar — the planets on one day read against a person's birth chart, not a list of dates.\nasterwise_get_dasha_transits — today's planets compared with a person's dasha lords."),
        annotations=mcp_types.ToolAnnotations(
            title="Transits",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_transits(
        ctx: Context,
        from_date: str,
        to_date: str,
        ayanamsa: Optional[Literal["lahiri", "raman", "kp", "tropical"]] = Field(
            default=None,
            description="Zodiac: lahiri (default), raman or kp sidereal; tropical for Western sign changes.",
        ),
        birth: Optional[BirthData] = Field(
            default=None,
            description="Not needed. Accepted so older clients keep working; only its ayanamsa is read, when ayanamsa is not given.",
        ),
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Date-range transits."""
        async with tool_guard("asterwise_get_transits"):
            api_key = await require_api_key(ctx)
            zodiac = ayanamsa or (birth.ayanamsa if birth is not None else None) or "lahiri"
            body = {"from_date": from_date, "to_date": to_date, "ayanamsa": zodiac}
            data = await get_client().post(
                "/v1/astro/transits", api_key, body, timeout=10.0
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown(f"Transits {from_date} → {to_date}", d),
            )