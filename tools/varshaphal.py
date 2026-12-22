"""Varshaphal (Tajika annual solar return) MCP tools."""

from __future__ import annotations

from fastmcp import Context, FastMCP
import mcp.types as mcp_types

from client import get_client
from models import ResponseFormat, TimedBirthData
from runtime import (
    compact_description,
    tool_guard,
    format_tool_result,
    require_api_key,
    structured_markdown,
)


# year_lord keeps its old name for API compatibility but is the weekday (vara)
# lord; a bare "Year Lord" in the report reads as the Tajika year lord (Grok
# MCP review 2026-10-17).
VARSHAPHAL_MARKDOWN_LABELS = {
    "year_lord": "Year Lord (weekday lord; the Tajika year lord is Varsha Pati)",
}


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="asterwise_get_varshaphal",
        title="Varshaphal",
        description=compact_description("asterwise_get_varshaphal", "Computes the annual Tajika-style solar return for a four-digit civil year and returns Muntha, Pancha Adhikari metrics, Tajika aspects, and varshaphal positions. The Tajika year lord (Varsheshwara) is data.varsha_pati.planet; data.year_lord is the weekday (vara) lord at the return, kept under its old name.\n\nSECTION: WHAT THIS TOOL COVERS\nVarshaphal engine: solar return instant, weekday (vara) lord, muntha block, varsha pati election, five pancha adhikaris with bala components, tajika aspect arrays, and pairwise Tajika geometry including ithsala/musaripha flags. year must mean calendar year (e.g. 2026), not biological age — not enforced locally; wrong integers chart the wrong annual return. Not lifetime Vimshottari (asterwise_get_dasha) nor generic transit ingress lists (asterwise_get_transits). data.year_lord is the weekday (vara) lord, kept under its old name; the Tajika year lord (Varsheshwara) is data.varsha_pati.planet.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — baseline radix before annual overlay.\nAFTER: None.\n\nSECTION: INPUT CONTRACT\nyear is a plain int sent as target_year upstream; callers must supply the true Gregorian return year, not age.\n\nSECTION: OUTPUT CONTRACT\ndata.target_year (int)\ndata.ayanamsa (string)\ndata.solar_return_utc (string — ISO)\ndata.solar_return_jd (float)\ndata.natal_sun_longitude (float)\ndata.natal_lagna (string)\ndata.natal_lagna_index (int)\ndata.year_lord (string — weekday (vara) lord at the return; NOT the Tajika year lord, which is varsha_pati.planet)\ndata.vara_lord (string — same value as year_lord)\ndata.muntha:\n  rashi_index (int)\n  rashi (string)\n  age_years (int — completed years = target_year − birth year; Muntha = natal lagna sign + age_years)\n  muntha_lord (string or null)\ndata.planets{} — keys Sun..Ketu:\n  longitude (float)\n  rashi_index (int)\n  rashi (string)\n  degree (float)\n  is_retrograde (bool)\n  speed (float)\ndata.varshaphal_ascendant_longitude (float)\ndata.varshaphal_ascendant_sign (string — Sanskrit sign name derived from the ascendant longitude)\ndata.varshaphal_ascendant_sign_index (int — sign index 0-11, where 0=Mesha and 11=Meena)\ndata.varsha_pati:\n  planet (string)\n  role (string)\n  pancha_vargeeya_bala (float)\n  kshetra_bala (float)\n  uchcha_bala (float)\n  election_fallback (string or null — 'muntha_pati_no_aspect' when no adhikari aspects the Varsha Lagna, so the Muntha Pati is taken; else null)\n  moon_election (string or null — 'cancer_lagna_exception' or 'nocturnal_tri_rasi_exception' when the Moon is elected under that exception, 'disqualified' when the Moon aspected but was passed over; else null)\ndata.pancha_adhikaris[] — five objects:\n  role (string)\n  planet (string)\n  pancha_vargeeya_bala, kshetra_bala, uchcha_bala, hadda_bala, dreshkana_bala, navamsa_bala (floats)\n  aspects_ascendant (bool)\n  tajika_aspect_houses_matched[] (int array)\n  tajika_aspect_angles_matched[] (array)\n  separation_from_asc_deg (float)\ndata.pancha_vargeeya_bala{} — keyed by role (float values)\ndata.tajika_aspects[] — one per Pancha Adhikari:\n  planet (string)\n  role (string)\n  separation_from_asc_deg (float)\n  matched_standard_angles[] (array)\n  aspect_house_from_lagna (int)\n  aspects_ascendant (bool)\ndata.tajika_planet_pairs[] — each:\n  planet_a, planet_b (strings)\n  house_a, house_b (int)\n  diff_ab, diff_ba (int — house distance each way)\n  aspect_ab, aspect_ba (string — Tajika aspect name, e.g. 'mitra', 'labha', 'shatru', 'vikrama', plus 'conjunction' for the same sign; seven grahas only (no Rahu/Ketu); houses are whole sign)\n  is_ithsala (bool — the gap between their degrees is closing by true daily motion, within orb_limit)\n  ithsala_type ('poorna' | 'vartamana' | null)\n  is_vakra (bool — ithsala with a retrograde planet: vakra-ithasala)\n  is_musaripha (bool — within orb_limit, gap opening)\n  faster_planet (string — by true daily motion at the solar return)\n  orb_degrees (float — gap between the two planets' degrees within their signs)\n  orb_limit (float — mean deeptamsa)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — year not range-checked here.\n\nINVALID_PARAMS (upstream):\n  — Upstream 422 if year is before the birth year; surfaces as MCP INTERNAL_ERROR with the API message.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Feeding age instead of civil year silently mis-orients the return — caller responsibility.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dasha — multi-decade Vimshottari, not one solar return.\nasterwise_get_transits — ingress/station timeline, not annual Tajika chart."),
        annotations=mcp_types.ToolAnnotations(
            title="Varshaphal",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_varshaphal(
        ctx: Context,
        birth: TimedBirthData,
        year: int,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    ) -> str:
        """Varshaphal solar return."""
        async with tool_guard("asterwise_get_varshaphal"):
            api_key = await require_api_key(ctx)
            body = {**birth.to_api_dict(), "target_year": year}
            data = await get_client().post("/v1/astro/varshaphal", api_key, body, timeout=20.0)
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown(
                    f"Varshaphal ({year})", d, labels=VARSHAPHAL_MARKDOWN_LABELS
                ),
            )
    @mcp.tool(
        name="asterwise_get_varshaphal_saham",
        title="Varshaphal Saham",
        description=compact_description("asterwise_get_varshaphal_saham", "Computes all 10 Tajika Saham (sensitive points) for a Varshaphal solar return chart. Sahams are the Tajika equivalent of Arabic Parts — mathematically derived zodiac points that focus the annual horoscope on specific life themes.\n\nSECTION: WHAT THIS TOOL COVERS\nSaham formula: A − B + C (C = Ascendant, except Mitra: Venus, Santapa: the Sripati 6th house cusp), with a conditional +30° correction applied when C does not fall in the forward zodiacal arc from B to A (tested by longitude, as in the worked examples of Tajika Neelakanthi's commentaries). This conditional is the defining classical Tajika Saham rule — without it, results are wrong. Day and night formulas differ: A and B swap at night (except Vyapara, Vivaha and Santapa) based on whether the solar return falls during daytime or nighttime at the birth location. Punya Saham (Fortune) and Vidya Saham are computed first because Yashas (Fame), Mitra (Friends) and Mahatmya (Status) use them as operands. The Saham lord (planet ruling the sign where the Saham falls) is the Sahamesha — its strength, house placement, and Tajika aspects to the Varsha Ascendant determine whether the theme manifests positively or is obstructed.\n\n10 Sahams returned:\n  punya — Fortune and Luck (Moon-Sun day / Sun-Moon night)\n  vidya — Education and Learning (Sun-Moon day)\n  yashas — Fame and Reputation (Jupiter-Punya day) — uses Punya as operand\n  mitra — Friends and Allies (Vidya-Punya+Venus day) — uses Vidya and Punya as operands\n  mahatmya — Greatness and Status (Punya-Mars day) — uses Punya as operand\n  asha — Desires and Fulfillment (Saturn-Venus day)\n  karmakarya — Action and Profession (Mars-Mercury day)\n  vyapara — Business and Trade (Mars-Mercury, day and night)\n  vivaha — Marriage and Relationships (Venus-Saturn, day and night)\n  santapa — Sorrow and Stress (Saturn-Moon + 6th house cusp, day and night)\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_varshaphal — understand the base solar return chart (Varsha Pati, Muntha, Varsha Ascendant) before interpreting Saham lords. The Saham is meaningless without knowing which house it occupies from the Varsha Ascendant.\nAFTER: asterwise_get_varshaphal_harsha_bala — assess the Saham lord's positional happiness score to determine ease or difficulty of manifestation.\n\nSECTION: INPUT CONTRACT\nSame as asterwise_get_varshaphal — BirthData plus year.\nyear (required int): The Gregorian calendar year of the solar return, sent upstream as target_year. Not age — the civil year (e.g. 2026). Feeding age instead of year silently produces the wrong return.\ntime (required): Solar return Ascendant is time-sensitive. Accurate birth time is required for reliable Saham interpretation.\n\nSECTION: OUTPUT CONTRACT\ndata.target_year (int — calendar year of the solar return)\ndata.ayanamsa (string — ayanamsa system used, e.g. 'lahiri')\ndata.solar_return_utc (string — ISO UTC timestamp of solar return moment)\ndata.is_day_return (bool — true if solar return occurs between sunrise and sunset; determines which Saham formula variant is used)\ndata.varshaphal_ascendant_longitude (float — Varsha Ascendant in degrees; all 10 Saham longitudes are computed relative to this)\ndata.total (int — always 10)\ndata.sahams[] — 10 objects in order [punya, vidya, yashas, mitra, mahatmya, asha, karmakarya, vyapara, vivaha, santapa]:\n  slug (string — lowercase key, e.g. 'punya')\n  name (string — full display name, e.g. 'Punya Saham')\n  theme (string — life area, e.g. 'Fortune and Luck')\n  longitude (float — Saham longitude in degrees 0–360)\n  rashi_index (int — 0–11, 0=Mesha)\n  rashi (string — Sanskrit sign name, e.g. 'Mesha')\n  degree_in_sign (float — degrees within the sign)\n  saham_lord (string — classical lord of the sign where Saham falls)\n  formula_used (string — describes whether day or night formula was applied and which planets were operands, e.g. 'day: Moon - Sun + Asc' or 'day: Saturn - Moon + 6th house cusp (Sripati)')\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nSLOW_COMPUTE — internally runs the full solar return computation (Newton iteration to the return nearest the birthday + house computation) before deriving Sahams.\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call): None — BirthData Pydantic only.\nINVALID_PARAMS (upstream): None — upstream rejection surfaces as MCP INTERNAL_ERROR.\nINTERNAL_ERROR: Any upstream API failure or timeout → MCP INTERNAL_ERROR\nEdge cases:\n  — Day/night determination uses sunrise/sunset at the birth coordinates for the solar return date. Polar latitudes where sunrise cannot be computed → MCP INTERNAL_ERROR.\n  — year is a Gregorian year, not age — always verify the caller passes the civil year.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_varshaphal — returns the full base solar return chart including Muntha, Varsha Pati, and planet positions; Saham points are not included there.\nasterwise_get_varshaphal_harsha_bala — scores planet positional happiness; this tool computes zodiac points, not planet positions.\nasterwise_get_gemstone_recommendations — birthchart gemstone recommendations, unrelated to Tajika Saham."),
        annotations=mcp_types.ToolAnnotations(
            title="Varshaphal Saham",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_varshaphal_saham(
        ctx: Context,
        birth: TimedBirthData,
        year: int,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    ) -> str:
        """Compute Tajika Saham sensitive points for a Varshaphal solar return."""
        async with tool_guard("asterwise_get_varshaphal_saham"):
            api_key = await require_api_key(ctx)
            body = {**birth.to_api_dict(), "target_year": year}
            data = await get_client().post(
                "/v1/astro/varshaphal/saham", api_key, body, timeout=20.0
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Varshaphal Saham", d),
            )
    @mcp.tool(
        name="asterwise_get_varshaphal_harsha_bala",
        title="Varshaphal Harsha Bala",
        description=compact_description("asterwise_get_varshaphal_harsha_bala", "Computes Harsha Bala (positional happiness score) for all 7 classical planets in a Varshaphal solar return chart. Maximum 20 per planet (4 components × 5 points each).\n\nSECTION: WHAT THIS TOOL COVERS\nHarsha Bala is entirely distinct from Pancha Vargeeya Bala. Pancha Vargeeya Bala measures mathematical strength (sign dignity, exaltation arc, divisional chart fractions). Harsha Bala measures whether a planet is positionally comfortable — does it occupy the right house, sign, hemisphere, and return type for its nature? A planet with high Pancha Vargeeya Bala (60/80) but zero Harsha Bala has the capacity to deliver results, but does so through stress, delay, and frustration. A Year Lord (Varsha Pati) with 0 Harsha Bala signals a difficult year even when it wins the Pancha Adhikari election.\n\n4 Components (5 points each, maximum 20):\n1. STHANA — Happy house placement in the Varsha chart (whole-sign houses from the Varsha Ascendant's sign, not natal Ascendant):\n   Sun=9th, Moon=3rd, Mars=6th, Mercury=1st, Jupiter=11th, Venus=5th, Saturn=12th.\n2. SWAKSHETRA/UCCHA — Planet in its own sign (Swakshetra) or sign of exaltation (Uccha).\n3. PUM-STRI (Gender/Hemisphere) — masculine planets (Sun, Mars, Jupiter) in houses 4–6 or 10–12; feminine planets (Moon, Mercury, Venus, Saturn) in houses 1–3 or 7–9.\n4. DINA-RATRI (Day/Night) — masculine planets in a day return, feminine (incl. Mercury) in a night return.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_varshaphal — identify the Year Lord (Varsha Pati) before interpreting Harsha Bala. The Year Lord's Harsha Bala is the most actionable number in this response.\nAFTER: asterwise_get_varshaphal_saham — use Harsha Bala to assess whether each Saham lord can deliver its theme with ease or difficulty.\n\nSECTION: INPUT CONTRACT\nSame as asterwise_get_varshaphal — BirthData plus year.\nyear (required int): The Gregorian civil year of the solar return, sent upstream as target_year. Not age.\ntime (required): Solar return ascendant and house positions are time-sensitive.\n\nSECTION: OUTPUT CONTRACT\ndata.target_year (int)\ndata.ayanamsa (string)\ndata.solar_return_utc (string — ISO UTC of solar return moment)\ndata.is_day_return (bool — true if solar return falls between sunrise and sunset; directly determines Dina-Ratri component results for all planets)\ndata.varshaphal_ascendant_longitude (float — Varsha Ascendant in degrees; all house placements are measured from this)\ndata.planets[] — 7 objects (Sun, Moon, Mars, Mercury, Jupiter, Venus, Saturn in that order):\n  planet (string — planet name)\n  harsha_bala (int — total score 0–20)\n  max_harsha_bala (int — always 20)\n  varsha_house (int — planet's house in the Varsha chart, 1–12, from Varsha Ascendant)\n  rashi_index (int — 0–11, 0=Mesha)\n  rashi (string — Sanskrit sign name)\n  components{} — four keys:\n    sthana{}: earned (bool), points (int — 0 or 5), happy_house (int), actual_house (int), description (string)\n    swakshetra_uccha{}: earned (bool), points (int — 0 or 5), in_own_sign (bool), in_exaltation (bool), current_rashi_index (int)\n    pum_stri{}: earned (bool), points (int — 0 or 5), gender (string — 'male'|'female'), happy_hemisphere (string), actual_house (int)\n    dina_ratri{}: earned (bool), points (int — 0 or 5), happy_period (string), actual_period (string — 'day' or 'night')\n  interpretation (string — qualitative label: 'Excellent', 'Strong', 'Moderate', 'Weak', or 'Very weak')\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nSLOW_COMPUTE — internally runs the full solar return computation (Newton iteration to the return nearest the birthday) before deriving Harsha Bala.\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call): None — BirthData Pydantic only.\nINVALID_PARAMS (upstream): None — upstream rejection surfaces as MCP INTERNAL_ERROR.\nINTERNAL_ERROR: Any upstream API failure or timeout → MCP INTERNAL_ERROR\nEdge cases:\n  — Rahu and Ketu are excluded — Harsha Bala is defined only for the 7 classical grahas.\n  — Polar latitudes where sunrise/sunset cannot be computed affect is_day_return → MCP INTERNAL_ERROR.\n  — year is a Gregorian year, not age.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_varshaphal — returns Pancha Vargeeya Bala (mathematical strength out of 80) for the Pancha Adhikaris; Harsha Bala (positional happiness out of 20) is a completely different measurement returned by this tool.\nasterwise_get_varshaphal_saham — derives sensitive zodiac points; this tool scores planet positional comfort.\nasterwise_get_chart_strength — Shadbala for the natal chart, not Tajika Harsha Bala for the solar return."),
        annotations=mcp_types.ToolAnnotations(
            title="Varshaphal Harsha Bala",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_varshaphal_harsha_bala(
        ctx: Context,
        birth: TimedBirthData,
        year: int,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    ) -> str:
        """Compute Harsha Bala positional happiness scores for a Varshaphal solar return."""
        async with tool_guard("asterwise_get_varshaphal_harsha_bala"):
            api_key = await require_api_key(ctx)
            body = {**birth.to_api_dict(), "target_year": year}
            data = await get_client().post(
                "/v1/astro/varshaphal/harsha-bala", api_key, body, timeout=20.0
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Varshaphal Harsha Bala", d),
            )