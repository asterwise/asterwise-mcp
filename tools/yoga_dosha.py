"""Yoga detection, dosha analysis, and remedies."""

from __future__ import annotations

from fastmcp import Context, FastMCP


import mcp.types as mcp_types

from client import get_client
from dosha_layout import doshas_md
from models import BirthData, ResponseFormat, TimedBirthData
from runtime import (
    compact_description,
    tool_guard,
    format_tool_result,
    require_api_key,
    structured_markdown,
)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="asterwise_get_yogas",
        title="Yogas",
        description=compact_description("asterwise_get_yogas", "Evaluates the natal chart for named classical yogas. Each hit returns its category, formation text, the classical texts it is drawn from (classical_sources), a modern summary, and keywords.\n\nSECTION: WHAT THIS TOOL COVERS\nDetects an open-ended set of named yogas and emits the data.yogas[] list. Every rule follows a cited verse (classical_sources) and the platform rules: conjunction is the same sign, benefic/malefic follows Parashara (Mercury joined by a malefic and a waning Moon are malefic), Raj / Dharma / Dhana pairs need exchange, conjunction or MUTUAL aspect (one label per pair; '↔' only for two-way relations), a combust or war-losing planet adds a qualifier such as ' [combust: Mercury]' instead of removing the yoga, special wealth combinations read 'Dhana Yoga (combination 41.N)', and a flank of the Sun holding both a benefic and a malefic adds ' (mixed)'; categories include raja_yogas, dhana_yogas, pancha_mahapurusha, chandra_yogas, surya_yogas, kartari_yogas, amala_yogas, or unknown while metadata is pending. House lords are by whole sign from the lagna; aspect-based yogas use full Parashari graha drishti only (BPHS Ch.26). Viparita follows Phaladeepika (dusthana lord in 6/8/12). Amala = natural benefic in the 10th from Lagna or Moon. House lords are whole sign from the lagna, so lordship yogas are also returned at polar latitudes. It does not return the Graha Drishti matrix (see asterwise_get_natal_chart data.graha_drishti), Shadbala scores, or divisional charts. New yogas may appear without API versioning.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — same birth tuple should be understood before interpreting yoga names.\nAFTER: asterwise_get_doshas — complementary affliction scan on the same chart.\n\nSECTION: INPUT CONTRACT\nBirthData follows the global contract. Unknown birth time: omit time (a sunrise chart is cast and birth_time_provided=false); time='00:00' is read as midnight, not as an unknown time. House-based yogas are then approximate.\n\nSECTION: OUTPUT CONTRACT\ndata.yogas[] — each object:\n  yoga_name (string)\n  category (string — 'raja_yogas', 'dhana_yogas', 'pancha_mahapurusha', 'chandra_yogas', 'surya_yogas', 'kartari_yogas', 'amala_yogas', or 'unknown' while metadata is pending)\n  formation (string — empty when yoga has no JSON entry yet)\n  modern_summary (string)\n  keywords[] (string array)\n  classical_sources[] — { text (string), section (string or null — topic, not an edition-dependent chapter number) }\n  needs_birth_time (bool — true when the yoga depends on the lagna and no birth time was given)\ndata.birth_time_provided (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — Dates outside 1800-01-01 to 2099-12-31 → MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Graha Drishti lives only on asterwise_get_natal_chart, not in data.yogas[].\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_natal_chart — supplies graha_drishti and base chart rows, not the yoga catalogue.\nasterwise_get_panchanga — Panchanga yoga (Sun+Moon sum) is unrelated to these natal yogas."),
        annotations=mcp_types.ToolAnnotations(
            title="Yogas",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_yogas(
        ctx: Context,
        birth: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Chart yogas."""
        async with tool_guard("asterwise_get_yogas"):
            api_key = await require_api_key(ctx)
            data = await get_client().post("/v1/astro/yoga", api_key, birth.to_api_dict())
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Yogas", d),
            )
    @mcp.tool(
        name="asterwise_get_doshas",
        title="Doshas",
        description=compact_description("asterwise_get_doshas", "Checks one person's Vedic birth chart for 13 traditional doshas, such as Mangal, Kala Sarpa, Pitru and Shani dosha. It says which are present, with the type, any traditional cancellations, a short summary and traditional remedies. Read the cancellations before calling a dosha final.\n\nSECTION: WHAT THIS TOOL COVERS\nMaps mangal_dosha, shani_dosha, shrapit_dosha, grahan_dosha, kaal_sarp, kaal_amrit, guru_chandal, kemadruma_dosha, papa_kartari, pitru_dosha, gandmool_dosha, nadi_dosha, and gulika — each with present, types[], details{}, needs_birth_time, interpretation_summary, keywords, remedies[]. Conjunction is the same sign everywhere (Grahan, Guru Chandal, Shrapit). Kaal Sarp returns its named type (Anant … Sheshnag, by Rahu's house); the reverse arc is the separate kaal_amrit bucket. Kemadruma follows BPHS 37.11 (details.formed; cancelled only by a graha in a kendra from the lagna). pitru_dosha uses the eleven BPHS 83.20–83.30 combinations (as asterwise_get_pitra_dosha). Gulika uses the day or night table (BPHS 3.67) and the Vedic weekday. It does not replace compatibility Nadi scoring (asterwise_get_compatibility) or Shadbala (asterwise_get_chart_strength). Cancellation arrays inside details (e.g. mangal_dosha) must be read before treating a dosha as final. Aspects are full Parashari graha drishti counted from the aspecting planet's sign (Mars 4/7/8, Jupiter 5/7/9, Saturn 3/7/10, Rahu 7); house lords (e.g. the Pitru 9th lord) are whole sign from the lagna. Works at polar latitudes: the lagna comes from the ascendant when quadrant cusps cannot be computed.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — chart familiarity before dosha interpretation.\nAFTER: asterwise_get_remedies — classical remedial suggestions after dosha review.\n\nSECTION: INPUT CONTRACT\nBirth date, local time, latitude, longitude and timezone (asterwise_geocode finds them for a city). If the birth time is unknown, leave time out (never 00:00, which means midnight); doshas that need the ascendant are then marked needs_birth_time.\n\nSECTION: OUTPUT CONTRACT\ndata.doshas — thirteen doshas (json repeats three of them under their old names, kala_sarpa, kala_amrita and paap_kartari, until 2027-02-01):\n  mangal_dosha, shani_dosha, shrapit_dosha, grahan_dosha, kaal_sarp, kaal_amrit, guru_chandal, kemadruma_dosha, papa_kartari, pitru_dosha, gandmool_dosha, nadi_dosha, gulika\nEach value:\n  present (bool)\n  types[] (string array — kaal_sarp: its named type; guru_chandal: 'with Rahu'/'with Ketu')\n  needs_birth_time (bool — true when the bucket depends on the lagna and no birth time was given)\n  details{} (object — mangal_dosha includes present_by_placement, mars_house, from_moon, from_venus, reference_points[], per_reference[], severity (placement tier from the lagna, kept even when cancelled), cancellations[] (only real cancellations, only when Mars is placed), notes[], benefic_aspects_not_counted[], d9_present (null: D9 is not computed); kemadruma_dosha includes formed, cancellations[]; pitru_dosha includes combinations[], combinations_detail[], indicators[], severity (null); gulika includes longitude, sign_index, sign_name, house, dosha_sensitive, period ('day'/'night'), vedic_weekday; other keys vary)\n  interpretation_summary (string or null)\n  keywords (array or null)\n  remedies[] (string array or null)\ndata.birth_time_provided (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Fields that the API also returns under an old name appear once in markdown, under the new name; json has both until the old names end on 2027-02-01. Markdown puts the details into sentences; ids, nulls and values that only repeat another one are in json. When needs_birth_time is true, markdown lists the dosha under \"Cannot be decided without the birth time\" (unless a part that does not need the birth time settles it) and marks each line that depends on the Lagna or on the place of the Moon, which were worked out for sunrise.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — Dates outside 1800-01-01 to 2099-12-31 → MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Many doshas include cancellation lists inside details — read before concluding severity.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_chart_strength — planet strength (Shadbala), not doshas.\nasterwise_get_compatibility — matching two charts, including Nadi dosha between them."),
        annotations=mcp_types.ToolAnnotations(
            title="Doshas",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_doshas(
        ctx: Context,
        birth: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Dosha analysis."""
        async with tool_guard("asterwise_get_doshas"):
            api_key = await require_api_key(ctx)
            data = await get_client().post("/v1/astro/dosha", api_key, birth.to_api_dict())
            return format_tool_result(
                data,
                response_format,
                doshas_md,
            )
    @mcp.tool(
        name="asterwise_get_remedies",
        title="Remedies",
        description=compact_description("asterwise_get_remedies", "Derives classical remedial prescriptions from planetary weakness, dusthana lordship or placement, and combustion. Returns mantra, lifestyle, charity, and dignity tables.\n\nSECTION: WHAT THIS TOOL COVERS\nBuilds data.recommended_remedies[] for grahas judged weak or afflicted plus data.planet_dignities[] for all nine planets. It is not Lal Kitab totka advice (asterwise_get_lal_kitab_remedies) nor a curated gem safety brief (asterwise_get_gemstone_recommendations). Empty recommended_remedies[] means no weak planets were flagged — not an error.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — chart context before choosing remedies.\nAFTER: asterwise_get_gemstone_recommendations — optional focused gem briefing.\n\nSECTION: INPUT CONTRACT\nBirthData follows the global contract.\n\nSECTION: OUTPUT CONTRACT\ndata.recommended_remedies[] — each object:\n  planet (string)\n  dignity (string — e.g. 'debilitated', 'enemy', 'neutral')\n  rashi (string)\n  house (int)\n  is_dusthana_lord (bool — rules the 6th, 8th or 12th sign from the lagna)\n  in_dusthana_house (bool — placed in the 6th, 8th or 12th)\n  is_combust (bool — within the Sun's combustion orb)\n  reason (string)\n  mantra (string)\n  repetitions (int — typically 108)\n  deity (string)\n  gemstone (string)\n  colour (string)\n  metal (string)\n  fast_day (string)\n  charity (string)\n  action_daily (string)\n  action_weekly (string)\ndata.planet_dignities[] — nine objects: planet, dignity, rashi, house (int)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — Dates outside 1800-01-01 to 2099-12-31 → MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Empty data.recommended_remedies[] when no weak grahas — valid success.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_lal_kitab_remedies — household Lal Kitab totkas, not mantra/gem classical rows.\nasterwise_get_gemstone_recommendations — gemstone roles and contraindications only, not full lifestyle remedies."),
        annotations=mcp_types.ToolAnnotations(
            title="Remedies",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_remedies(
        ctx: Context,
        birth: TimedBirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Classical-style remedies."""
        async with tool_guard("asterwise_get_remedies"):
            api_key = await require_api_key(ctx)
            data = await get_client().post("/v1/astro/remedies", api_key, birth.to_api_dict())
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Remedies", d),
            )
    @mcp.tool(
        name="asterwise_get_gemstone_recommendations",
        title="Gemstone Recommendations",
        description=compact_description("asterwise_get_gemstone_recommendations", "Computes Ratna-style gemstone picks and cautions from the natal chart. Returns the primary and role-based stones, secondary options, contraindications and a safety note.\n\nSECTION: WHAT THIS TOOL COVERS\nSurfaces data.primary, yogakaraka/fifth/ninth/atmakaraka gems, secondary, contraindicated[], and note. The lagna lord is always a functional benefic, so primary is never withheld for lordship. Every slot carries contraindicated (bool) and caution (string|null); contraindicated:true means do not wear that gem for this role (dusthana or 3rd/11th lord with no trikona — the Sun or Moon as 8th lord are exempt — debilitated, or combust — same rule as asterwise_get_crystal_recommendations_natal). It does not emit mantra or fasting guidance (asterwise_get_remedies) or Lal Kitab totkas (asterwise_get_lal_kitab_remedies). A planet in contraindicated[] that also holds a slot is flagged contraindicated:true in that slot.\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart — confirm chart before wearing advice.\nAFTER: asterwise_get_remedies — broader remedial programme if needed.\n\nSECTION: INPUT CONTRACT\nBirthData follows the global contract.\n\nSECTION: OUTPUT CONTRACT\ndata.primary:\n  planet (string)\n  reason (string)\n  gemstone (string)\n  substitute_gemstone (string)\n  metal (string)\n  colour (string)\n  note (string)\n  contraindicated (bool — true means do not wear that gem for this role)\n  caution (string or null)\ndata.yogakaraka_gem — { planet (string), gemstone (string), contraindicated (bool), caution (string or null) } or null when the lagna has no yogakaraka\ndata.fifth_lord_gem — { planet (string), gemstone (string), contraindicated (bool), caution (string or null) }\ndata.ninth_lord_gem — { planet (string), gemstone (string), contraindicated (bool), caution (string or null) }\ndata.atmakaraka_gem — { planet (string), gemstone (string), contraindicated (bool), caution (string or null) }\ndata.secondary — the first usable second gem: the yogakaraka, 9th lord, 5th lord or Atmakaraka gem, in that order, skipping the lagna lord's and any contraindicated one, with role naming the slot; null when none is usable\ndata.contraindicated[] — { planet (string), gemstone (string), reason (string) } — dusthana (6/8/12) and 3rd/11th lords that own no trikona (the Sun or Moon as 8th lord are exempt), debilitated planets, combust planets\ndata.note (string — safety disclaimer)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — Dates outside 1800-01-01 to 2099-12-31 → MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — A 5th/9th lord that also owns a dusthana keeps contraindicated:false with a caution naming the dusthana.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_remedies — mantras, fasting, charity rows, not a gem matrix.\nasterwise_get_lal_kitab_remedies — Lal Kitab actions, not classical Ratna picks."),
        annotations=mcp_types.ToolAnnotations(
            title="Gemstone Recommendations",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_gemstone_recommendations(
        ctx: Context,
        birth: TimedBirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Gemstones."""
        async with tool_guard("asterwise_get_gemstone_recommendations"):
            api_key = await require_api_key(ctx)
            data = await get_client().post("/v1/astro/gemstones", api_key, birth.to_api_dict())
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Gemstone recommendations", d),
            )