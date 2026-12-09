"""Dream symbol database MCP tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from fastmcp import Context, FastMCP
import mcp.types as mcp_types

from client import get_client, safe_segment
from models import ResponseFormat
from runtime import (
    compact_description,
    tool_guard,
    format_tool_result,
    require_api_key,
    structured_markdown,
)


# The API accepts exactly these; an enum stops a model guessing others
# (Grok tried 'water', which is a symbol, not a category).
DreamCategory = Literal[
    "animals", "nature", "people", "places", "objects", "actions", "body", "abstract"
]


def register(mcp: FastMCP) -> None:

    @mcp.tool(
        name="asterwise_get_dream_symbols",
        title="Dream Symbols",
        description=compact_description("asterwise_get_dream_symbols", "Returns dream symbols from the database with dual-tradition interpretation: Jungian/Western psychological analysis and traditional Vedic dream-symbol meaning. 500 symbols across 8 categories. Optionally filter by category.\n\nSECTION: WHAT THIS TOOL COVERS\nEach symbol includes: Jungian meaning and archetype (Shadow, Self, Anima, Animus, Great Mother, Wise Old Man, Hero, Trickster, Persona), Vedic dream meaning with Shubha/Ashubha (auspicious/inauspicious) classification, vedic_source tradition label per entry, traditions_agree field flagging where East and West conflict, emotional tone, 2-3 context variants, and related symbol slugs. The traditions_agree='conflict' entries are significant — e.g. Owl (West=wisdom; Vedic=inauspicious death omen), Wedding (West=union; Vedic=inauspicious, medical-astrological tradition warns illness), Gold (West=the Self; Vedic=financial loss warning in medical-astrological tradition). Valid categories: animals, nature, people, places, objects, actions, body, abstract.\n\nSECTION: WORKFLOW\nBEFORE: None — standalone.\nAFTER: asterwise_get_dream_symbol — get full detail for a specific symbol.\n\nSECTION: INPUT CONTRACT\ncategory (optional): One of animals, nature, people, places, objects, actions, body, abstract. Omit for all 500 symbols.\n\nSECTION: OUTPUT CONTRACT\ndata.total (int)\ndata.category_filter (string or null)\ndata.symbols[] — each:\n  slug (string)\n  name (string)\n  category (string)\n  jungian_meaning (string)\n  jungian_archetype (string)\n  vedic_meaning (string)\n  vedic_auspicious (bool or null — null = mixed/context-dependent)\n  vedic_source (string)\n  traditions_agree (string — 'agree'|'conflict'|'partial')\n  emotional_tone (string)\n  themes[] (string array — for AI synthesis)\n  context_variants[] — { context (string), meaning (string) }\n  related_symbols[] (4 slugs: curated links first, then the most similar symbols by category, themes and meaning; reciprocal; every slug exists)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json — symbol array. response_format=markdown — formatted catalogue. Both return identical data.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP — static database.\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (upstream): Invalid category → 422.\nINTERNAL_ERROR: Any upstream API failure → MCP INTERNAL_ERROR\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dream_symbol — single symbol detail by name.\nasterwise_interpret_dream — finds the symbols a dream text names."),
        annotations=mcp_types.ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_dream_symbols(
        ctx: Context,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
        category: Annotated[
            DreamCategory | None,
            Field(description="One of the 8 categories; omit for all 500 symbols."),
        ] = None,
    ) -> str:
        """Get dream symbol database."""
        async with tool_guard("asterwise_get_dream_symbols"):
            api_key = await require_api_key(ctx)
            params: dict[str, Any] | None = None
            if category:
                params = {"category": category}
            data = await get_client().get(
                "/v1/dreams/symbols", api_key, params, timeout=30.0
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Dream Symbols", d),
            )
    @mcp.tool(
        name="asterwise_get_dream_symbol",
        title="Dream Symbol",
        description=compact_description("asterwise_get_dream_symbol", "Lookup a specific dream symbol by slug or name (case-insensitive). Returns full dual-tradition interpretation including Jungian archetype, Vedic dream meaning with auspiciousness, context variants, and related symbols.\n\nSECTION: WHAT THIS TOOL COVERS\nSingle symbol lookup with complete detail. Use for dream journaling apps, AI-powered dream interpretation (the themes[] field is designed for synthesis), and cross-tradition comparison. Notable tradition conflicts: Snake (Western=transformation; Vedic=partial — white snake=auspicious, black chasing=inauspicious). Elephant=auspicious both traditions (Ganesha). Crow=inauspicious both traditions (Yama's messenger). Wedding=conflict (West=union; Vedic=inauspicious).\n\nSECTION: WORKFLOW\nBEFORE: None — standalone.\nAFTER: None.\n\nSECTION: INPUT CONTRACT\nname: Symbol slug or display name. Examples: 'snake', 'eagle', 'childhood-home', 'lotus', 'black-dog'\n\nSECTION: OUTPUT CONTRACT\nSame shape as each symbol in asterwise_get_dream_symbols — full single symbol object.\n\nSECTION: RESPONSE FORMAT\nresponse_format=json — single symbol object. response_format=markdown — formatted interpretation card. Both return identical data.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (upstream): Unknown symbol → 404, surfaces as MCP INTERNAL_ERROR.\nINTERNAL_ERROR: Any upstream API failure → MCP INTERNAL_ERROR\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dream_symbols — full database listing with optional category filter.\nasterwise_interpret_dream — finds the symbols a dream text names."),
        annotations=mcp_types.ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_get_dream_symbol(
        ctx: Context,
        name: str,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    ) -> str:
        """Lookup a specific dream symbol."""
        async with tool_guard("asterwise_get_dream_symbol"):
            api_key = await require_api_key(ctx)
            data = await get_client().get(
                f"/v1/dreams/symbol/{safe_segment(name)}",
                api_key,
                timeout=15.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown(f"Dream Symbol: {name}", d),
            )
    @mcp.tool(
        name="asterwise_interpret_dream",
        title="Find Symbols in a Dream",
        description=compact_description("asterwise_interpret_dream", "Finds the dream symbols a dream text names and returns their stored traditional readings. It matches words only: it does not write a reading of the dream, reads English only, does not read negation ('no snake' still finds Snake), and its readings are traditional texts, not advice.\n\nSECTION: WHAT THIS TOOL COVERS\nSend the dream as the dreamer tells it. Words are matched against symbol names and aliases (singular, plural and common verb forms), longest name first ('teeth falling out' before 'teeth'), so the same text always gives the same answer and nothing is generated. Each symbol found comes back once, in the order the text first names it, with the words that named it, the situations whose words the text also uses, and the full symbol (Western dream-book, Jungian and classical Indian dream-text readings). Limits: text in other languages finds little or nothing; no sense of who did what to whom. Present the readings as traditional texts; do not add predictions or advice they do not contain.\n\nSECTION: WORKFLOW\nBEFORE: None — standalone.\nAFTER: asterwise_get_dream_symbol — look up a slug from a symbol's related_symbols.\n\nSECTION: INPUT CONTRACT\ntext (required string, 1-5,000 characters): The dream as the dreamer tells it, in English.\nmax_symbols (optional int, 1-25, default 10): Most symbols to return, in the order the text names them.\n\nSECTION: OUTPUT CONTRACT\ndata.symbols_found (int — different symbols the text names, before max_symbols)\ndata.matches[] — in the order the text first names them, each:\n  slug (string)\n  name (string)\n  matched_words[] (string array — the words of the text that named it, once per mention)\n  word_position (int — index of the first matched word, 0 = first word)\n  matching_situations[] — { context (string), meaning (string) }, most shared words first; empty when none fits, then read symbol.traditional_meaning\n  symbol (object — the full symbol, same shape as asterwise_get_dream_symbol)\ndata.tone_counts (object — emotional tone to number of returned symbols, most frequent first)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json — match list. response_format=markdown — formatted list. Both return identical data.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP — word matching against a static database.\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local): Empty text, text over 5,000 characters, or max_symbols outside 1-25.\nINVALID_PARAMS (upstream): Invalid body → 422.\nINTERNAL_ERROR: Any upstream API failure → MCP INTERNAL_ERROR\nA text that names no symbol is not an error: symbols_found=0 and matches=[].\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dream_symbol — one symbol by name, when the symbol is already known.\nasterwise_get_dream_symbols — the database listing with optional category filter."),
        annotations=mcp_types.ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def asterwise_interpret_dream(
        ctx: Context,
        text: Annotated[
            str,
            Field(
                min_length=1,
                max_length=5000,
                description="The dream as the dreamer tells it, in English (up to 5,000 characters).",
            ),
        ],
        max_symbols: Annotated[
            int,
            Field(ge=1, le=25, description="Most symbols to return (1-25), in the order the text names them."),
        ] = 10,
        response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    ) -> str:
        """Find the dream symbols a dream text names."""
        async with tool_guard("asterwise_interpret_dream"):
            api_key = await require_api_key(ctx)
            data = await get_client().post(
                "/v1/dreams/interpret",
                api_key,
                {"text": text, "max_symbols": max_symbols},
                timeout=15.0,
            )
            return format_tool_result(
                data,
                response_format,
                lambda d: structured_markdown("Dream Symbols Found", d),
            )
