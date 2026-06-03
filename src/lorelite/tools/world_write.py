"""
LangChain tool wrappers for World Architect document writes (Phase 1).

Unlike the SpecLite tools (read-only), these tools let the World Architect
Agent persist documents incrementally as it generates them.  Each call is
individually validated by ``write_world_doc``; on failure the tool returns a
plain-English error string so the agent can self-correct and retry that single
document without losing any previously written context.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 2) — world formation.
Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3) — region generation write tools.
Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4) — adjacency write tools.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3) — region file schema.
"""

import logging

from langchain_core.tools import tool

from lorelite.tools.filesystem import (
    natural_location_path,
    planet_path,
    region_path,
    validate_region_template_citations,
    write_world_doc,
)

logger = logging.getLogger(__name__)


@tool
def write_planet(content: str) -> str:
    """Write PLANET.md to disk.

    ``content`` must be a complete markdown document whose very first line is
    ``# 1. Overview`` and whose Overview body is ≤512 characters.

    Returns ``"OK: wrote <path>"`` on success, or a plain-English error
    message describing what to fix so the call can be retried.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 2).
    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 3).
    """
    try:
        path = write_world_doc(planet_path(), content)
        logger.info("write_planet -> %s", path)
        return f"OK: wrote {path}"
    except ValueError as exc:
        logger.warning("write_planet rejected: %s", exc)
        return f"ERROR: {exc}. Fix the content and call write_planet again."
    except Exception as exc:
        logger.error("write_planet failed: %s", exc)
        return f"ERROR: {exc}"


@tool
def write_natural_location(name: str, content: str) -> str:
    """Write a natural location file to disk.

    Args:
        name: Location identifier used as the filename stem, e.g.
            ``'Crimson_Desert'``.  Spaces are converted to underscores;
            non-alphanumeric characters are stripped automatically.
        content: Complete markdown document.  Must start with
            ``# 1. Overview``.  Overview body ≤512 characters.
            Section 2 (Geography) should contain the citation
            ``(!SpecLite, docs/world/PLANET.md, 5)``.

    Returns ``"OK: wrote <path>"`` on success, or a plain-English error
    message describing what to fix so the call can be retried.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3).
    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.1).
    """
    try:
        path = natural_location_path(name)

        # Validate at least one region citation
        import re as _re
        if not _re.search(r"\(!SpecLite,\s*docs/world/locations/regions/", content):
            return (
                "ERROR: Location must cite at least one region file. "
                "Add (!SpecLite, docs/world/locations/regions/<RegionName>.md) "
                "to the Geography section (# 2. Geography)."
            )

        written_path = write_world_doc(path, content)
        logger.info("write_natural_location('%s') -> %s", name, written_path)
        return f"OK: wrote {written_path}"
    except ValueError as exc:
        logger.warning("write_natural_location('%s') rejected: %s", name, exc)
        return f"ERROR: {exc}. Fix the content and call write_natural_location again."
    except Exception as exc:
        logger.error("write_natural_location('%s') failed: %s", name, exc)
        return f"ERROR: {exc}"


@tool
def write_region(name: str, content: str) -> str:
    """Write a region file to disk.

    Args:
        name: Region identifier used as the filename stem, e.g.
            ``'Ironspine_Plateau'``. Spaces converted to underscores.
        content: Complete markdown document. Must start with
            ``# 1. Overview``. Overview body ≤512 characters.
            Section 2 (Geography) must contain
            ``(!SpecLite, docs/world/PLANET.md, 5)``.
            Section 3 (Template) must contain EXACTLY ONE citation of
            ``(!SpecLite, docs/templates/regions/LAND_MASS.md)`` or
            ``(!SpecLite, docs/templates/regions/WATER_MASS.md)``.
            Section 5 (Location Quota) must contain ``location_count: N``
            where N is a positive integer.
            Do NOT include ``# 6. Adjacency`` — that is appended later.

    Returns ``"OK: wrote <path>"`` on success, or a plain-English error
    message describing what to fix.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3).
    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3).
    """
    import re as _re
    try:
        # Standard doc validation (Overview heading + ≤512 chars)
        path = region_path(name)

        # Validate exactly one template citation
        template_citations = validate_region_template_citations(content)
        if len(template_citations) == 0:
            return (
                "ERROR: Region must cite exactly one docs/templates/regions/ file "
                "(LAND_MASS.md or WATER_MASS.md), found 0. "
                "Add (!SpecLite, docs/templates/regions/LAND_MASS.md) or "
                "(!SpecLite, docs/templates/regions/WATER_MASS.md) to Section 3."
            )
        if len(template_citations) > 1:
            return (
                f"ERROR: Region must cite exactly one docs/templates/regions/ file, "
                f"found {len(template_citations)}: {template_citations}. "
                "Remove extra template citations so only one remains."
            )

        # Validate location_count field
        if not _re.search(r"location_count:\s*\d+", content):
            return (
                "ERROR: Region must contain 'location_count: N' (a positive integer) "
                "in the Location Quota section (# 5. Location Quota)."
            )
        count_match = _re.search(r"location_count:\s*(\d+)", content)
        if count_match and int(count_match.group(1)) <= 0:
            return "ERROR: location_count must be a positive integer (greater than 0)."

        written_path = write_world_doc(path, content)
        logger.info("write_region('%s') -> %s", name, written_path)
        return f"OK: wrote {written_path}"
    except ValueError as exc:
        logger.warning("write_region('%s') rejected: %s", name, exc)
        return f"ERROR: {exc}. Fix the content and call write_region again."
    except Exception as exc:
        logger.error("write_region('%s') failed: %s", name, exc)
        return f"ERROR: {exc}"


@tool
def write_region_adjacency(region_name: str, adjacent_names: list[str]) -> str:
    """Append an adjacency section to an existing region file.

    Args:
        region_name: The region whose adjacency section to write,
            e.g. ``'Ironspine_Plateau'``.
        adjacent_names: List of adjacent region name identifiers,
            e.g. ``['Sanguine_Sea', 'Ashfall_Highlands']``.
            Must not include ``region_name`` itself.

    Returns ``"OK: updated <path>"`` on success, or a plain-English error.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.1).
    """
    from lorelite.tools.filesystem import append_to_world_doc, region_path as _region_path, sanitize_filename as _sf
    try:
        # Reject self-links
        safe_self = _sf(region_name)
        safe_neighbors = [_sf(n) for n in adjacent_names]
        if safe_self in safe_neighbors:
            return (
                f"ERROR: Region '{region_name}' cannot list itself as adjacent. "
                "Remove it from adjacent_names."
            )

        path = _region_path(region_name)
        lines = ["# 6. Adjacency"]
        for neighbor in adjacent_names:
            lines.append(f"- (!SpecLite, docs/world/locations/regions/{_sf(neighbor)}.md)")
        section_content = "\n".join(lines) + "\n"
        append_to_world_doc(path, section_content)
        logger.info("write_region_adjacency('%s') -> appended %d neighbors", region_name, len(adjacent_names))
        return f"OK: updated {path}"
    except Exception as exc:
        logger.error("write_region_adjacency('%s') failed: %s", region_name, exc)
        return f"ERROR: {exc}"


@tool
def write_location_adjacency(location_name: str, adjacent_names: list[str]) -> str:
    """Append an adjacency section to an existing natural location file.

    Args:
        location_name: The location whose adjacency section to write,
            e.g. ``'Crimson_Desert'``.
        adjacent_names: List of adjacent location name identifiers.
            Must not include ``location_name`` itself.

    Returns ``"OK: updated <path>"`` on success, or a plain-English error.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.2).
    """
    from lorelite.tools.filesystem import append_to_world_doc, natural_location_path as _nlp, sanitize_filename as _sf
    try:
        # Reject self-links
        safe_self = _sf(location_name)
        safe_neighbors = [_sf(n) for n in adjacent_names]
        if safe_self in safe_neighbors:
            return (
                f"ERROR: Location '{location_name}' cannot list itself as adjacent. "
                "Remove it from adjacent_names."
            )

        path = _nlp(location_name)
        lines = ["# 6. Adjacency"]
        for neighbor in adjacent_names:
            lines.append(f"- (!SpecLite, docs/world/locations/natural/{_sf(neighbor)}.md)")
        section_content = "\n".join(lines) + "\n"
        append_to_world_doc(path, section_content)
        logger.info("write_location_adjacency('%s') -> appended %d neighbors", location_name, len(adjacent_names))
        return f"OK: updated {path}"
    except Exception as exc:
        logger.error("write_location_adjacency('%s') failed: %s", location_name, exc)
        return f"ERROR: {exc}"


def get_world_write_tools() -> list:
    """Return the write tools for the World Architect Agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4).
    """
    return [write_planet, write_natural_location]


def get_region_write_tools() -> list:
    """Return the write tools for the Region Generation Agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3).
    """
    return [write_region]


def get_adjacency_write_tools() -> list:
    """Return the write tools for adjacency integration nodes.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4).
    """
    return [write_region_adjacency, write_location_adjacency]
