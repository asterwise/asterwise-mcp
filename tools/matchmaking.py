"""Matchmaking and compatibility (classical Ashtakoota and South Indian systems)."""

from __future__ import annotations

import re
from typing import Any

from fastmcp import Context, FastMCP

import mcp.types as mcp_types

from client import get_client
from dosha_layout import PLAIN_WORDS
from models import BirthData, MatchPerson, NakshatraPerson, ResponseFormat
from readable import cut
from runtime import (
    compact_description,
    tool_guard,
    format_tool_result,
    require_api_key,
    structured_markdown,
    without_ids_and_nulls,
)


# Counted from 0, as the API counts them.
_NAKSHATRAS = (
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra", "Punarvasu", "Pushya", "Ashlesha",
    "Magha", "Purva Phalguni", "Uttara Phalguni", "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta", "Shatabhisha", "Purva Bhadrapada",
    "Uttara Bhadrapada", "Revati",
)
# "Is Veto: Yes" on a check that passed reads as a veto; the field says what kind of check it is.
_LABELS = {
    "is_veto": "Can Rule Out A Match When It Fails", "has_veto": "A Veto Still Counts",
    "nadi_cancelled": "Nadi Canceled", "bhakoot_cancelled": "Bhakoot Canceled", "cancelled_doshas": "Canceled Doshas",
    "hard_veto": "Ruled Out By Rajju Or Vedha", "rajju_severity": "Rajju Severity (Out Of 5)", "rajju_severity_label": "Shared Rajju Group",
    "person_a_manglik": "Person 1 Manglik", "person_a_severity": "Person 1 Severity", "person_a_cancellations": "Person 1 Cancellations",
    "person_b_manglik": "Person 2 Manglik", "person_b_severity": "Person 2 Severity", "person_b_cancellations": "Person 2 Cancellations",
    "nadi_dosha_cancelled": "Nadi Dosha Canceled", "bhakoot_dosha_cancelled": "Bhakoot Dosha Canceled",
}


# Codes of the API in words, by field. The first is the sign-lord exception that sets a failed check aside.
_CODES = {
    "exception": {
        "same_sign_lord": "both Moon signs have the same lord",
        "friendly_sign_lords": "the lords of the two Moon signs are friends",
        "opposite_signs": "the two Moon signs are opposite each other",
    },
    "match_status": {
        "none_manglik": "neither partner is Manglik",
        "both_manglik_balanced": "both partners are Manglik, at the same level",
        "both_manglik_unequal": "both partners are Manglik, at different levels",
        "mismatch": "one partner is Manglik and the other is not",
        "not_checked": "not checked, because it needs the birth details of both people",
    },
}
_RULE_NUMBER = re.compile(r",? ?\(#\d+\)|, #\d+(?=\))")  # "(#92)" and "(Nadi Dosha, #99)" name the API's own rulebook


def _in_words(value: Any, key: str = "") -> Any:
    """The answer with codes in words and empty lists as "none"; a code that is new here stays as it is."""
    if isinstance(value, str):
        text = _RULE_NUMBER.sub("", _CODES.get(key, {}).get(value, value))
        for code, words in PLAIN_WORDS.items():
            text = text.replace(code, words)
        return text
    if value in ([], {}):
        return "none"
    if isinstance(value, list):
        return [_in_words(v, key) for v in value]
    return {k: _in_words(v, k) for k, v in value.items()} if isinstance(value, dict) else value


def _concern(item: Any, told: dict[str, str]) -> Any:
    """A Rajju or Vedha among the concerns as one line; its text, when it stands at the top already, is not said again."""
    if not isinstance(item, dict) or not isinstance(item.get("description"), str) or not isinstance(item.get("veto_type"), str):
        return item
    name, text = item["veto_type"], item["description"]
    at_the_top = told.get(name.lower(), "")
    if at_the_top and (text == at_the_top or text == f'(same as "Description" under {name})'):  # a repeat, or the pointer to it
        text, known = f"see {name} at the top", at_the_top
    else:
        known = text
    more = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in without_ids_and_nulls(item).items() if k not in ("veto_type", "description") and str(v) not in known)
    return f"{name}, counted against the match{f' ({more})' if more else ''}: {text}"


def _named_nakshatras(data: dict[str, Any]) -> dict[str, Any]:
    """The answer with the names of the two Moon nakshatras instead of their numbers (15 is Vishakha)."""
    answer = data.get("data")
    more = answer.get("supplementary") if isinstance(answer, dict) else None
    vedha = more.get("vedha") if isinstance(more, dict) else None
    if not isinstance(vedha, dict):
        return data
    named = {
        k: _NAKSHATRAS[v] if k in ("boy_nakshatra", "girl_nakshatra") and type(v) is int and 0 <= v < 27 else v
        for k, v in vedha.items()
    }
    return {**data, "data": {**answer, "supplementary": {**more, "vedha": named}}}


_TIME_FLAGS = ("birth_time_provided", "person1_birth_time_provided", "person2_birth_time_provided")


def _how_given(person1: Any, person2: Any, *, mangal: bool = False) -> list[str]:
    """One line for each person whose birth time is not known: what the result then rests on."""
    # Mangal dosha needs both charts: with one person given by nakshatra it is not checked at all.
    mangal = mangal and not any(isinstance(person, NakshatraPerson) for person in (person1, person2))
    lines = []
    for who, person in (("Person 1", person1), ("Person 2", person2)):
        if isinstance(person, NakshatraPerson):
            lines.append(f"- **{who}**: given by nakshatra ({person.nakshatra}, pada {person.nakshatra_pada}), without birth details")
        elif person.time is None:
            result = "the points and the Manglik result" if mangal else "the result"
            lines.append(
                f"- **{who}**: no birth time, so the chart of sunrise was used. The Moon moves on during the day, and {result} can "
                "change with it. Somebody who knows their nakshatra and pada can give those instead"
            )
    return lines


def _without_time_flags(data: dict[str, Any]) -> dict[str, Any]:
    """The answer without the yes-or-no fields about birth times, which the lines at the top have said."""
    answer = data.get("data")
    if isinstance(answer, dict):
        return {**data, "data": _without_time_flags(answer)}
    return {k: v for k, v in data.items() if k not in _TIME_FLAGS}


def _count_md(title: str, label: str, count: str, out_of: str) -> Any:
    """Layout for a match that counts points or passes: the result first, then the details."""

    def layout(data: dict[str, Any], given: list[str]) -> str:
        answer = data["data"] if isinstance(data.get("data"), dict) else data
        top: list[str] = []
        if answer.get(count) is not None and answer.get(out_of) is not None:
            level = answer.get("compatibility_level")
            level = level if isinstance(level, str) else ""
            top.append(f"- **{label}**: {cut(answer[count])} of {cut(answer[out_of])}{f' ({level})' if level else ''}")
            if answer.get("hard_veto") is True:
                top.append("- **Ruled out by Rajju or Vedha**: yes, whatever the count")
            told = (count, out_of, *(("compatibility_level", "compatibility_level_id") if level else ()))
            answer = {k: v for k, v in answer.items() if k not in told}
            data = {**data, "data": answer} if isinstance(data.get("data"), dict) else answer
        body = structured_markdown("All details", _in_words(without_ids_and_nulls(_without_time_flags(data))), labels=_LABELS)
        return "\n".join([f"## {title}", "", *top, *given, *([""] if top or given else []), body])

    return layout


_dashakoot_md = _count_md("Dashakoot", "Score", "total_score", "max_score")
_porutham_md = _count_md("Porutham", "Passed", "total_passed", "total_poruthams")
_thirumana_md = _count_md("Thirumana Porutham", "Passed", "total_passed", "total_poruthams")


def _score_line(answer: dict[str, Any]) -> list[str]:
    score, highest, level = answer.get("total_score"), answer.get("total_score_max"), answer.get("compatibility_level")
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return []
    level = f" ({level})" if isinstance(level, str) and level else ""
    if isinstance(highest, (int, float)) and highest > score:
        return [f"- **Score**: {score} to {highest} of 36{level}. The exact place of the Moon decides, and the pada leaves it open. "
                "The verdict and the points below are for the lower score"]
    return [f"- **Score**: {score} of 36{level}"]


def _mangal_told(mangal: dict[str, Any]) -> dict[str, Any]:
    """The Mangal comparison; a cancellation beside "Manglik: Yes" says that it was not enough."""
    out = dict(mangal)
    for who in ("person_a", "person_b"):
        found = out.get(f"{who}_cancellations")
        if out.get(f"{who}_manglik") is True and isinstance(found, list) and found:
            words = "; ".join(str(_in_words(x)) for x in found)
            out[f"{who}_cancellations"] = f"{words}. This does not cancel it from every point, so the dosha still counts"
    return out


def _ashtakoota_md(data: dict[str, Any], given: list[str] | None = None) -> str:
    answer = data["data"] if isinstance(data.get("data"), dict) else data
    top = _score_line(answer)
    mangal = answer.get("mangal_compatibility")
    if isinstance(mangal, dict):
        if isinstance(mangal.get("match_status"), str):
            top.append(f"- **Mangal dosha**: {_in_words(mangal['match_status'], 'match_status')}")
        answer = {**answer, "mangal_compatibility": _mangal_told(mangal)}
        data = {**data, "data": answer} if isinstance(data.get("data"), dict) else answer
    if given is not None:
        top, data = [*top, *given], _without_time_flags(data)
        answer = data["data"] if isinstance(data.get("data"), dict) else data
    lines = ["## Ashtakoota (Guna Milan)", "", *top, *([""] if top else [])]
    lines += [
        "Rajju and Vedha are South Indian porutham checks, not kootas: they are shown beside the score and never change it. They follow Kalaprakasika (1917), whose sign-lord exception can set them aside; 'A Veto Still Counts' is yes only when one is not set aside.",
        "",
    ]
    kootas = data.get("kootas") or data.get("ashtakoota") or data.get("guna")
    if isinstance(kootas, list):
        lines.append("| Koota | Score | Max | Notes |")
        lines.append("|-------|-------|-----|-------|")
        for row in kootas:
            if isinstance(row, dict):
                lines.append(
                    f"| {row.get('name', '—')} | {row.get('score', '—')} | "
                    f"{row.get('max', '—')} | {row.get('notes', '')} |"
                )
        lines.append("")
    vetoes = answer.get("classical_vetoes") if isinstance(answer.get("classical_vetoes"), dict) else {}
    told: dict[str, str] = {}
    for code in ("rajju", "vedha"):
        block = vetoes.get(code)
        if not isinstance(block, dict):
            continue
        if block.get("counted"):
            state = "counted against the match"
        elif block.get("present"):
            state = "present, not counted (sign-lord exception)"
        else:
            state = "not present"
        lines.append(f"- **{code.title()}**: {state}. {block.get('description') or ''}".rstrip())
        told[code] = block.get("description") or ""
        vetoes = {**vetoes, code: {k: v for k, v in block.items() if k != "description"}}  # said just now
    if vetoes:
        answer = {**answer, "classical_vetoes": vetoes}
        narrative = answer.get("compatibility_narrative")
        if isinstance(narrative, dict) and isinstance(narrative.get("concerns"), list):
            answer["compatibility_narrative"] = {**narrative, "concerns": [_concern(c, told) for c in narrative["concerns"]]}
        data = {**data, "data": answer} if isinstance(data.get("data"), dict) else answer
    lines.append("")
    lines.append(structured_markdown("All details", _in_words(without_ids_and_nulls(data)), labels=_LABELS))
    return "\n".join(lines)


def register(mcp: FastMCP) -> None:
    def _pair_body(p1: BirthData | NakshatraPerson, p2: BirthData | NakshatraPerson) -> dict[str, Any]:
        return {"person1": p1.to_api_dict(), "person2": p2.to_api_dict()}

    @mcp.tool(
        name="asterwise_get_compatibility",
        title="Ashtakoota Compatibility",
        description=compact_description("asterwise_get_compatibility", "Scores traditional North Indian kundli matching (Ashtakoota, the 36-point Guna Milan) for two people. It returns the points for each of the eight kootas, the dosha checks and their exceptions, the Rajju and Vedha checks and a Mangal dosha comparison. It reports the traditional result; the choice stays with the couple.\n\nSECTION: WHAT THIS TOOL COVERS\nImplements classical Ashtakoota with eight weighted kootas (Varna through Nadi), dosha booleans and cancellations, Rajju and Vedha beside the score (South Indian porutham checks, not kootas; Kalaprakasika rules with its sign-lord exception, the same as asterwise_get_porutham), supplementary Mahendra and Stree Deergha checks, mangal compatibility, and a structured narrative. It is not Dashakoot (asterwise_get_dashakoot), Tamil Porutham (asterwise_get_porutham), or twelve-koota Thirumana (asterwise_get_thirumana_porutham).\n\nSECTION: WORKFLOW\nBEFORE: None.\nAFTER: Optional — asterwise_get_papasamyam (South Indian check).\n\nSECTION: INPUT CONTRACT\nperson1 (the groom) and person2 (the bride): each person's birth date, local time, latitude, longitude and timezone (asterwise_geocode finds them for a city). If a birth time is unknown, give nakshatra and nakshatra_pada instead of the birth details, for one person or for both; Mangal dosha is then not checked. If the nakshatra is not known either, leave time out (never 00:00, which means midnight); a sunrise chart is used.\n\nSECTION: OUTPUT CONTRACT\ndata.total_score (float — out of 36)\ndata.total_score_max (float — only for a person given by nakshatra, when the exact place of the Moon could add points; total_score is then the lowest possible)\ndata.kootas{} — keys varna, vashya, tara, yoni, graha_maitri, gana, bhakoot, nadi — each value float score\ndata.breakdown{} — the same scores under the old names (Varna, GrahaMaitri, ...); json only, removed on 2027-02-01\ndata.compatibility_level (string — verdict on the published Ashtakoota bands: 'Excellent', 'Very Good', 'Ordinary' or 'Not Recommended'; Nadi 0 is never recommended, Bhakoot 0 is never Excellent)\ndata.doshas{} — only keys that are true appear:\n  varna_dosha, vashya_dosha, tara_dosha, yoni_dosha, graha_maitri_dosha, gana_dosha, bhakoot_dosha, nadi_dosha (bool)\n  bhakoot_dosha_type (string — 'Dwi-Dwadash', 'Nav-Pancham', 'Shadashtak' or 'Same Rashi with Nadi Dosha')\ndata.dosha_cancellations{} — only keys that are true appear:\n  bhakoot_dosha_cancelled (bool — flag only; points unchanged)\n  nadi_dosha_cancelled (bool — the Nadi koota then scores 8)\ndata.analysis:\n  major_doshas (int)\n  cancelled_doshas (int)\n  verdict_reason (string or null — the reason for the verdict, e.g. 'Nadi Dosha', 'low match points')\n  recommendation (string)\ndata.classical_vetoes:\n  has_veto (bool — a Rajju or Vedha still counts against the match)\n  vedha — { present (bool), counted (bool — still counts after the sign-lord exception), description (string) }\n  rajju — { present (bool), counted (bool), description (string), rajju_type (string — 'Siro', 'Kantha', 'Udara', 'Kati', or 'Pada') }\n  exception (string or null — same_sign_lord, friendly_sign_lords or opposite_signs when it set a present Rajju or Vedha aside)\n  veto_note (string)\ndata.mangal_compatibility:\n  person_a_manglik (bool — after classical cancellation rules; null when not checked)\n  person_a_severity ('high' 7th/8th, 'medium' 1st/12th, 'lower' 2nd/4th, or null when not Manglik)\n  person_a_cancellations[] (string array — rules that cleared the dosha; empty when none applied)\n  person_b_manglik (bool — after classical cancellation rules; null when not checked)\n  person_b_severity (same tiers as person_a_severity)\n  person_b_cancellations[] (string array)\n  match_status (string — none_manglik, both_manglik_balanced, both_manglik_unequal, mismatch, or not_checked when a person was given by nakshatra)\n  description (string)\ndata.supplementary_checks:\n  mahendra — { is_auspicious (bool), distance (int), description (string) }\n  stree_deergha — { distance (int), quality (string), is_favorable (bool), description (string) }\ndata.compatibility_narrative:\n  overall (string)\n  strengths[] (string array)\n  concerns[] — strings, plus one { veto_type, severity, description, nakshatra_pair or body_part } object per Rajju or Vedha counted against the match\n  recommendation (string)\ndata.birth_time_provided (bool)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Fields that the API also returns under an old name appear once in markdown, under the new name; json has both until the old names end on 2027-02-01. Nulls, and ids whose name stands beside them, are only in json.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — malformed birth payloads surface as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — A high score can sit beside a counted Rajju or Vedha, and a present one may be set aside by the sign-lord exception — read classical_vetoes (counted, exception) before conclusions.\n  — Polar-latitude partners get the full dosha check (Mangal cancellations included).\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dashakoot — the ten-koota South Indian system.\nasterwise_get_porutham — the Tamil ten-porutham check."),
        annotations=mcp_types.ToolAnnotations(
            title="Ashtakoota Compatibility",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_compatibility(
        ctx: Context,
        person1: MatchPerson,
        person2: MatchPerson,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Ashtakoota (Guna Milan) score."""
        async with tool_guard("asterwise_get_compatibility"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/astro/matchmaking",
                api_key,
                _pair_body(person1, person2),
                timeout=20.0,
            )
            return format_tool_result(data, response_format, lambda d: _ashtakoota_md(d, _how_given(person1, person2, mangal=True)))
    @mcp.tool(
        name="asterwise_get_dashakoot",
        title="Dashakoot",
        description=compact_description("asterwise_get_dashakoot", "Computes the ten-koota Dashakoot grid for two charts and converts it to a ten-point score with percentage. Also returns boolean dosha flags and supplementary diagnostics.\n\nSECTION: WHAT THIS TOOL COVERS\nSouth Indian Kannada/Telugu style matching: each koota scores 0.0 or 1.0 with max_per_koota 1.0, decided by the same Tamil rules as asterwise_get_porutham, includes Nadi/Bhakoot/Rajju/Vedha blocks, Mahendra/Stree Deergha supplements, and Rajju/Vedha detail objects. It is not Ashtakoota 36-point (asterwise_get_compatibility) or Tamil porutham pass grid (asterwise_get_porutham).\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart for each native — context before regional scoring.\nAFTER: asterwise_get_papasamyam — optional malefic differential.\n\nSECTION: INPUT CONTRACT\nperson1 (the groom) and person2 (the bride): each person's birth date, local time, latitude, longitude and timezone. If a birth time is unknown, give nakshatra and nakshatra_pada instead of the birth details, for one person or for both.\n\nSECTION: OUTPUT CONTRACT\ndata.total_score (float — out of 10)\ndata.max_score (float — 10.0)\ndata.percentage (float)\ndata.compatibility_level (string)\ndata.kootas{} — keys dina, gana, mahendra, stree_deergha, yoni, rasi, rasi_adhipati, vashya, rajju, vedha — each float 0.0 or 1.0\ndata.koota_max{} — each value 1.0\ndata.breakdown{}, data.max_per_koota{} — the same under the old names (StreeDeergha, ...); json only, removed on 2027-02-01\ndata.doshas{}:\n  nadi_dosha (bool)\n  nadi_cancelled (bool)\n  bhakoot_dosha (bool)\n  bhakoot_cancelled (bool)\n  rajju_dosha (bool — after the Porutham sign-lord exception)\n  rajju_group_boy (string or value per upstream)\n  rajju_group_girl (string or value per upstream)\n  vedha_dosha (bool — after the Porutham sign-lord exception)\n  vedha_pair (string or value per upstream)\ndata.supplementary:\n  mahendra (object)\n  stree_deergha (object)\n  rajju — { boy_rajju, girl_rajju, same_rajju (bool), is_dosha (bool), description (string) }\n  vedha — { has_vedha (bool), boy_nakshatra (int, 0 = Ashwini; markdown shows the name), girl_nakshatra (same), description (string) }\n  dina_inclusive_count (int)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Fields that the API also returns under an old name appear once in markdown, under the new name; json has both until the old names end on 2027-02-01. Nulls, and ids whose name stands beside them, are only in json.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Read rajju/vedha supplementary objects before trusting the headline score.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_compatibility — North Indian 36-point Ashtakoota with different breakdown keys.\nasterwise_get_porutham — Tamil ten-porutham passed counts, not Dashakoot floats."),
        annotations=mcp_types.ToolAnnotations(
            title="Dashakoot",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_dashakoot(
        ctx: Context,
        person1: MatchPerson,
        person2: MatchPerson,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Dashakoot."""
        async with tool_guard("asterwise_get_dashakoot"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/astro/matchmaking/dashakoot",
                api_key,
                _pair_body(person1, person2),
                timeout=20.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: _dashakoot_md(_named_nakshatras(d), _how_given(person1, person2)),
            )
    @mcp.tool(
        name="asterwise_get_papasamyam",
        title="Papasamyam",
        description=compact_description("asterwise_get_papasamyam", "Compares malefic planets in two people's birth charts (Papa Samyam), a traditional South Indian matching check. It counts the Sun, Mars, Saturn, Rahu and Ketu in houses 1, 2, 4, 7, 8 and 12 from the ascendant (full points), the Moon (half) and Venus (a quarter), and says whether the two totals are in balance. It reports the traditional result; the choice stays with the couple.\n\nSECTION: WHAT THIS TOOL COVERS\nPapa Samyam balancing for marriage: per-person lagna/moon/venus scores, effective_score, cancellation flag, per-planet breakdown rows, then pairwise score_difference, compatible boolean, qualitative level ('Excellent', 'Good', 'Average', 'Incompatible'), imbalance direction, and threshold. Compatible means the bride's score does not exceed the groom's. It does not output Ashtakoota points (asterwise_get_compatibility) or porutham passes (asterwise_get_porutham).\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_compatibility — establish baseline match quality.\nAFTER: None.\n\nSECTION: INPUT CONTRACT\nEach person's birth date, local time, latitude, longitude and timezone (asterwise_geocode finds them for a city). The rule is not symmetric: the groom is person1 and the bride is person2.\n\nSECTION: OUTPUT CONTRACT\ndata.person1 and data.person2 — each:\n  lagna_score (float)\n  moon_score (float)\n  venus_score (float)\n  total_score (float)\n  effective_score (float)\n  cancellation (bool)\n  breakdown[] — each:\n    planet (string)\n    house_lagna (int)\n    house_moon (int)\n    house_venus (int)\n    weight_lagna (float)\n    weight_moon (float)\n    weight_venus (float)\n    score (float)\ndata.score_difference (float)\ndata.compatible (bool — bride's effective_score ≤ groom's)\ndata.compatibility_level (string — 'Excellent', 'Good', 'Average', or 'Incompatible')\ndata.imbalance (string — 'Balanced', 'Groom heavier', or 'Bride heavier')\ndata.threshold (float — how far the bride may exceed the groom; 0)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Both modes return identical underlying data — no fields are added, removed, or filtered by either mode.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — Both charts with zero malefics in the scanned houses → score_difference=0 and compatible=true (not an error).\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_doshas — doshas in one chart, not two charts compared.\nasterwise_get_compatibility — Guna Milan points out of 36."),
        annotations=mcp_types.ToolAnnotations(
            title="Papasamyam",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_papasamyam(
        ctx: Context,
        person1: BirthData,
        person2: BirthData,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Papa Samyam."""
        async with tool_guard("asterwise_get_papasamyam"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/astro/matchmaking/papasamyam",
                api_key,
                _pair_body(person1, person2),
                timeout=20.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Papa Samyam", d),
            )
    @mcp.tool(
        name="asterwise_get_porutham",
        title="Porutham",
        description=compact_description("asterwise_get_porutham", "Runs the Tamil ten-porutham checklist (South Indian rules) for two charts and counts passes out of ten. Also returns Rajju and Vedha condition booleans and per-porutham evidence objects.\n\nSECTION: WHAT THIS TOOL COVERS\nClassical Tamil marriage screening by the rules of Kalaprakasika (1917): Dinam, Ganam, Mahendra, Stree Deergha, Yoni, Rasi, Rasiyathipaty, Rajju, Vedha, Vasya — each with passed plus type-specific fields (counts, ganas, scores, rajju pairs, vedha flags, distances). A failed Rajju or Vedha sets rajju_veto/vedha_veto/hard_veto, unless the book's sign-lord exception holds (the two Moon signs have the same lord, friendly lords, or are opposite): then that porutham, like a failed Ganam or Rasi, is not counted against the match and its exception field says why. It is not twelve-koota Thirumana (asterwise_get_thirumana_porutham) or North Indian Ashtakoota (asterwise_get_compatibility).\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_natal_chart per native.\nAFTER: asterwise_get_thirumana_porutham — extended twelve-koota read if needed.\n\nSECTION: INPUT CONTRACT\nperson1 (the groom) and person2 (the bride): each person's birth date, local time, latitude, longitude and timezone. If a birth time is unknown, give nakshatra and nakshatra_pada instead of the birth details, for one person or for both.\n\nSECTION: OUTPUT CONTRACT\ndata.total_passed (int — out of 10)\ndata.total_poruthams (int — 10)\ndata.compatibility_level (string)\ndata.rajju_veto (bool)\ndata.vedha_veto (bool)\ndata.hard_veto (bool)\ndata.minimum_poruthams_met (bool — Rajju, Dinam, Ganam, Rasi and Yoni all pass)\ndata.poruthams{} — keyed by dina, gana, mahendra, stree_deergha, yoni, rasi, rasi_adhipati, rajju, vedha, vashya (data.breakdown has the same under the old names Dinam, Ganam, ...; json only, removed on 2027-02-01):\n  passed (bool), description (string)\n  rajju, vedha, gana, rasi: exception (string or null — same_sign_lord, friendly_sign_lords or opposite_signs when a failure is not counted)\n  dina: count (int — counted from the bride's star), position (int), tara (string)\n  gana: boy_gana (string), girl_gana (string)\n  yoni: boy_yoni (string), girl_yoni (string)\n  rasi: count (int)\n  rasi_adhipati: boy_lord (string), girl_lord (string)\n  rajju: boy_rajju (string), girl_rajju (string), boy_ascending (bool), girl_ascending (bool), is_veto (bool — always true here: a failure of this check can rule out the match)\n  vedha: is_veto (same)\n  stree_deergha: distance (int — counted from the bride's star; passes above 13)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Fields that the API also returns under an old name appear once in markdown, under the new name; json has both until the old names end on 2027-02-01. Nulls, and ids whose name stands beside them, are only in json.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — hard_veto aggregates Rajju/Vedha outcomes after the sign-lord exception — read poruthams (and each exception) before narrating success.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_thirumana_porutham — twelve poruthams including Nadi and Varna, not ten.\nasterwise_get_dashakoot — South Indian float scoring, not Tamil pass grid."),
        annotations=mcp_types.ToolAnnotations(
            title="Porutham",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_porutham(
        ctx: Context,
        person1: MatchPerson,
        person2: MatchPerson,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Tamil Porutham."""
        async with tool_guard("asterwise_get_porutham"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/astro/matchmaking/porutham",
                api_key,
                _pair_body(person1, person2),
                timeout=20.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: _porutham_md(d, _how_given(person1, person2)),
            )
    @mcp.tool(
        name="asterwise_get_thirumana_porutham",
        title="Thirumana Porutham",
        description=compact_description("asterwise_get_thirumana_porutham", "Evaluates twelve Tamil Thirumana poruthams for two charts, rates a counted Rajju by group, and returns an expanded breakdown map with tradition metadata.\n\nSECTION: WHAT THIS TOOL COVERS\nExtends the ten-porutham screen with Nadi and Varna plus a Rajju code per group (5=Siro, 4=Kantha, 3=Udara, 2=Kati, 1=Pada) and label for a counted Rajju; the book's exception always sets Siro and Kantha aside, so only 1-3 occur. Same rajju_veto/vedha_veto/hard_veto as asterwise_get_porutham, after the Kalaprakasika sign-lord exception. Not Ashtakoota (asterwise_get_compatibility) nor Dashakoot (asterwise_get_dashakoot).\n\nSECTION: WORKFLOW\nBEFORE: RECOMMENDED — asterwise_get_porutham — quick ten-koota pass before twelve-koota depth.\nAFTER: None.\n\nSECTION: INPUT CONTRACT\nperson1 (the groom) and person2 (the bride): each person's birth date, local time, latitude, longitude and timezone. If a birth time is unknown, give nakshatra and nakshatra_pada instead of the birth details, for one person or for both.\n\nSECTION: OUTPUT CONTRACT\ndata.total_passed (int — out of 12)\ndata.total_poruthams (int — 12)\ndata.compatibility_level (string)\ndata.rajju_veto (bool)\ndata.vedha_veto (bool)\ndata.hard_veto (bool)\ndata.rajju_severity (int — 0 unless a Rajju is counted; then 5=Siro, 4=Kantha, 3=Udara, 2=Kati, 1=Pada)\ndata.rajju_severity_label (string or null — group name when a Rajju is counted)\ndata.tradition (string — 'Tamil Thirumana Porutham')\ndata.poruthams{} — twelve keys: the ten of asterwise_get_porutham, nadi and varna (data.breakdown has the same under full names such as 'Gana Porutham'; json only, removed on 2027-02-01):\n  passed (bool)\n  plus type-specific fields following the same patterns as asterwise_get_porutham (counts, scores, rajju pairs, vedha flags, etc.)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json serialises the complete response as indented JSON — use this for programmatic parsing, typed clients, and downstream tool chaining. response_format=markdown renders the same data as a human-readable report. Fields that the API also returns under an old name appear once in markdown, under the new name; json has both until the old names end on 2027-02-01. Nulls, and ids whose name stands beside them, are only in json.\n\nSECTION: COMPUTE CLASS\nMEDIUM_COMPUTE\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local — caught before upstream call):\n  None — all validation is upstream.\n\nINVALID_PARAMS (upstream):\n  — None — upstream rejection surfaces as MCP INTERNAL_ERROR at the tool layer.\n\nINTERNAL_ERROR:\n  — Any upstream API failure or timeout → MCP INTERNAL_ERROR\n\nEdge cases:\n  — rajju_severity is 0 when Rajju is absent or set aside by the sign-lord exception — read it with rajju_veto.\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_porutham — ten poruthams only, no Nadi/Varna keys.\nasterwise_get_compatibility — North Indian 36-point schema, not Tamil porutham map."),
        annotations=mcp_types.ToolAnnotations(
            title="Thirumana Porutham",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_thirumana_porutham(
        ctx: Context,
        person1: MatchPerson,
        person2: MatchPerson,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN
    ) -> str:
        """Thirumana Porutham."""
        async with tool_guard("asterwise_get_thirumana_porutham"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/astro/matchmaking/thirumana-porutham",
                api_key,
                _pair_body(person1, person2),
                timeout=20.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: _thirumana_md(d, _how_given(person1, person2)),
            )