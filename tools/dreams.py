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
    ensure_fits,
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
DreamArchetype = Literal[
    "self", "shadow", "anima", "animus", "persona", "great_mother", "wise_old_man", "trickster", "hero"
]
DreamTone = Literal[
    "anxiety", "transformation", "auspicious", "warning", "grief",
    "power", "healing", "clarity", "confusion", "neutral",
]


# The most symbols in one answer: 50 is at most ~82 KB in either format
# (measured over every page of the 2,488-symbol database), 100 can pass
# the ~150 KB a chat app takes in one tool result.
MAX_PAGE = 50


def register(mcp: FastMCP) -> None:

    @mcp.tool(
        name="asterwise_get_dream_symbols",
        title="Dream Symbols",
        description=compact_description("asterwise_get_dream_symbols", "Searches and lists the dream symbol database, with every reading of each symbol. Each symbol has the classic Western dream-book reading with its situations, a Jungian reading and archetype, and the classical Indian dream texts' reading where those texts name the image.\n\nSECTION: WHAT THIS TOOL COVERS\nFilter by category, Jungian archetype, emotional tone or first letter; search names and aliases with q (best match first). Answers come at most 50 symbols at a time (limit 1-50, default 50) so they fit in a chat; data.matched says how many match, and offset with next_offset pages through the rest. traditions_agree compares the Western dream-book reading with the Indian texts: Death is 'conflict' (the Indian texts read it as auspicious), Crow is 'agree' (inauspicious), Snake is 'partial'; most symbols are 'not_comparable' because the Indian texts do not name them (vedic_in_texts=false).\n\nSECTION: WORKFLOW\nBEFORE: None — standalone.\nAFTER: asterwise_get_dream_symbol — full detail for one symbol.\n\nSECTION: INPUT CONTRACT\ncategory, archetype, tone (optional): Filters; the schema lists the values.\nq (optional string): Search names and aliases; best match first.\nletter (optional): First letter of the name.\nlimit, offset (optional): Page size (1-50, default 50) and start.\n\nSECTION: OUTPUT CONTRACT\ndata.total (int — symbols in this answer)\ndata.matched (int — symbols matching the filters and q, across all pages)\ndata.offset (int)\ndata.next_offset (int — offset for the next page; absent on the last page)\ndata.category_filter (string — only when category is given)\ndata.query (string — only when q is given)\ndata.symbols[] — sorted by name, or best match first with q; each:\n  slug (string — fixed id, never renamed or reused)\n  name (string)\n  aliases[] (string array — other words for the image, lower case, English)\n  category (string)\n  traditional_meaning (string — classic Western dream-book reading; absent for symbols that tradition does not cover)\n  jungian_meaning (string)\n  jungian_archetype (string)\n  jungian_archetype_id (string — fixed id of jungian_archetype)\n  vedic_meaning (string — the Indian texts' reading, or a statement that they do not name the image)\n  vedic_in_texts (bool — true when the dream chapters of the Agni, Matsya and Brahmavaivarta Puranas or the Charaka and Sushruta Samhitas name the image)\n  vedic_auspicious (bool or null — null when the texts give both readings or do not name the image)\n  traditions_agree (string — 'agree'|'conflict'|'partial'|'not_comparable')\n  emotional_tone (string)\n  themes[] (string array)\n  context_variants[] — { context (string), meaning (string) }, most common first\n  related_symbols[] (4 slugs: hand-picked links first, then the most similar symbols by category, themes and meaning; reciprocal; every slug exists)\n\nSECTION: RESPONSE FORMAT\nresponse_format=json — symbol array. response_format=markdown — formatted catalogue. Both return identical data.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP — static database.\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (local): category, archetype or tone outside its list, letter not a single letter, limit outside 1-50, or a negative offset.\nINVALID_PARAMS (upstream): Invalid parameters → 422.\nINTERNAL_ERROR: Any upstream API failure → MCP INTERNAL_ERROR\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dream_symbol — single symbol detail by name.\nasterwise_interpret_dream — finds the symbols a dream text names."),
        annotations=mcp_types.ToolAnnotations(
            title="Dream Symbols",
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
            Field(description="One of the 8 categories; omit for every category."),
        ] = None,
        q: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=100,
                description="Search names and aliases, any case, singular or plural; themes match too.",
            ),
        ] = None,
        archetype: Annotated[
            DreamArchetype | None,
            Field(description="Only symbols with this Jungian archetype id."),
        ] = None,
        tone: Annotated[
            DreamTone | None,
            Field(description="Only symbols with this emotional tone."),
        ] = None,
        letter: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=1,
                pattern="^[A-Za-z]$",
                description="Only symbols whose name starts with this letter.",
            ),
        ] = None,
        limit: Annotated[
            int | None,
            Field(ge=1, le=MAX_PAGE, description="Most symbols in this answer (1-50, default 50). Page with offset."),
        ] = None,
        offset: Annotated[
            int,
            Field(ge=0, description="Skip this many matches, for paging with limit."),
        ] = 0,
    ) -> str:
        """Search and list the dream symbol database."""
        async with tool_guard("asterwise_get_dream_symbols"):
            api_key = await require_api_key(ctx)
            filters: dict[str, Any] = {
                "category": category, "q": q, "archetype": archetype,
                "tone": tone, "letter": letter, "limit": limit or MAX_PAGE,
                "offset": offset or None,
            }
            params = {k: v for k, v in filters.items() if v is not None} or None
            data = await get_client().get(
                "/v1/dreams/symbols", api_key, params, timeout=30.0
            )
            return ensure_fits(
                format_tool_result(
                    data,
                    response_format,
                    lambda d: structured_markdown("Dream Symbols", d),
                ),
                "Ask for a smaller limit and page with offset.",
            )

    @mcp.tool(
        name="asterwise_get_dream_symbol",
        title="Dream Symbol",
        description=compact_description("asterwise_get_dream_symbol", "Looks up one dream symbol by slug, name or alias, in any case, singular or plural. Returns the classic Western dream-book reading with its situations, the Jungian reading and archetype, the classical Indian dream texts' reading where they name the image, and related symbols.\n\nSECTION: WHAT THIS TOOL COVERS\nSingle symbol with complete detail. traditions_agree compares the Western dream-book reading with the Indian texts: Death is 'conflict' (the Indian texts read it as auspicious), Crow is 'agree' (inauspicious), Snake is 'partial'; most symbols are 'not_comparable' because the Indian texts do not name them (vedic_in_texts=false).\n\nSECTION: WORKFLOW\nBEFORE: None — standalone.\nAFTER: None.\n\nSECTION: INPUT CONTRACT\nname: Symbol slug, name or alias. Examples: 'snake', 'Snakes', 'cobra', 'teeth falling out', 'childhood-home'\n\nSECTION: OUTPUT CONTRACT\nSame shape as each symbol in asterwise_get_dream_symbols — full single symbol object.\n\nSECTION: RESPONSE FORMAT\nresponse_format=json — single symbol object. response_format=markdown — formatted interpretation card. Both return identical data.\n\nSECTION: COMPUTE CLASS\nFAST_LOOKUP\n\nSECTION: ERROR CONTRACT\nINVALID_PARAMS (upstream): Unknown symbol → 404; the message names the nearest symbols.\nINTERNAL_ERROR: Any upstream API failure → MCP INTERNAL_ERROR\n\nSECTION: DO NOT CONFUSE WITH\nasterwise_get_dream_symbols — search and list the database with filters.\nasterwise_interpret_dream — finds the symbols a dream text names."),
        annotations=mcp_types.ToolAnnotations(
            title="Dream Symbol",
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
            title="Find Symbols in a Dream",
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
