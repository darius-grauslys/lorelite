"""
Citation validation helpers for LoreLite pipeline nodes.

After writing or building markdown content, nodes can call
:func:`validate_citations_warn` to check whether all
``(!SpecLite, ...)`` citations resolve to real files.
Genuine errors are logged as warnings; forward references to files
that will be created later are silently ignored.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4) — character timeline integration.
"""

from __future__ import annotations

import logging
import os
import re

from lorelite.tools.speclite import call_speclite_lint_content

logger = logging.getLogger(__name__)

# Paths that don't exist yet but will be created later — safe to ignore.
_FORWARD_REFERENCE_PREFIXES = (
    "docs/world/history/",
    "docs/world/locations/constructed/",
)

# Paths that may or may not exist yet (character being created this step).
_SOFT_WARN_PREFIXES = (
    "docs/world/characters/",
)

# Paths that should definitely already exist — flag these as genuine errors.
_MUST_EXIST_PREFIXES = (
    "docs/world/PLANET.md",
    "docs/world/locations/natural/",
    "docs/world/locations/regions/",
    "docs/world/species/",
)


def _extract_cited_path(message: str) -> str:
    """Pull the docs/world/... path out of a lint error message."""
    # Messages look like: "Cited file does not exist: /abs/path/docs/world/..."
    # or: "Cited file does not exist: docs/world/..."
    match = re.search(r"(docs/world/\S+)", message)
    if match:
        return match.group(1).rstrip(".")
    return message


def _is_forward_reference(cited_path: str) -> bool:
    """Return True if the path is a known future-generated file."""
    for prefix in _FORWARD_REFERENCE_PREFIXES:
        if prefix in cited_path:
            return True
    return False


def _is_soft_warn(cited_path: str) -> bool:
    """Return True if the path is in a category that may not exist yet."""
    for prefix in _SOFT_WARN_PREFIXES:
        if prefix in cited_path:
            return True
    return False


def validate_citations_warn(
    content: str,
    virtual_path: str = "content",
    project_root: str = "",
) -> list[str]:
    """Validate SpecLite citations in *content*, returning genuine error messages.

    Forward-reference paths (history/, constructed/) are silently ignored.
    Character paths produce a soft warning but are not returned as errors.
    All other missing-file citations are returned as genuine errors and logged.

    The pipeline never halts — this function only logs; callers decide
    what to do with returned errors.

    :param content: Markdown string to validate.
    :param virtual_path: Label for error reporting (e.g. 'Eldrin_Starweaver.md').
    :param project_root: Project root for resolving paths. Defaults to CWD.
    :returns: List of genuine error message strings (may be empty).
    """
    result = call_speclite_lint_content(content, virtual_path, project_root)

    if result.get("result") == "PASS":
        return []

    errors = result.get("meta", {}).get("errors", [])
    genuine: list[str] = []

    for err in errors:
        msg = err.get("message", "")
        cited_path = _extract_cited_path(msg)

        if _is_forward_reference(cited_path):
            # Expected — file will be created later in the pipeline.
            continue

        if _is_soft_warn(cited_path):
            logger.debug(
                "Citation may not exist yet (character in progress): %s in %s",
                cited_path, virtual_path,
            )
            continue

        # Genuine bad citation — log and collect.
        logger.warning(
            "Bad citation in %s: %s",
            virtual_path,
            msg,
        )
        genuine.append(msg)

    return genuine
