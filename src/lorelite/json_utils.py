"""
Robust JSON parsing utilities for LoreLite pipeline nodes.

LLM responses frequently contain unescaped control characters or surrounding
prose that cause ``json.loads()`` to fail.  The helpers here apply a layered
fallback strategy so pipeline nodes can call a single function without
duplicating recovery logic.

Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1) — retry wrapper semantics.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)


def parse_json_robust(text: str) -> dict:
    """Parse *text* as JSON, applying layered fallbacks for LLM-generated output.

    The strategy tries, in order:

    1. Direct parse with ``strict=False``.
    2. Extract the first ``{...}`` substring and parse.
    3. Strip triple-backtick fences (`` ```json...``` ``) and parse.

    All attempts use ``strict=False`` so embedded control characters are
    tolerated.  If every layer fails, the last ``json.JSONDecodeError`` is
    raised.

    :param text: Raw text to parse.
    :returns: The parsed JSON object (always a ``dict`` in current usage).
    :raises json.JSONDecodeError: If none of the fallback layers succeed.
    """
    last_error: json.JSONDecodeError

    # Layer 1: direct parse
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError as e:
        last_error = e

    # Layer 2: bracket strip
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            result = json.loads(text[start : end + 1], strict=False)
            logger.debug("parse_json_robust: bracket-strip fallback succeeded")
            return result
        except json.JSONDecodeError as e:
            last_error = e

    # Layer 3: fence strip
    stripped = re.sub(r"```(?:json)?\s*([\s\S]*?)```", r"\1", text).strip()
    try:
        result = json.loads(stripped, strict=False)
        logger.debug("parse_json_robust: fence-strip fallback succeeded")
        return result
    except json.JSONDecodeError as e:
        last_error = e

    raise last_error
