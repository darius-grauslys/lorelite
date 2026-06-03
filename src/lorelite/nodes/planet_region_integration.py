"""Phase 1.25 pipeline node — Planet-Region Citation Integration.

After all regions are generated, this pure-Python node appends a Regions
section to PLANET.md that cites every generated region file. This creates
bidirectional citations: region files already cite PLANET.md §5 (Geography),
and PLANET.md §7 (Regions) now cites every region.

Downstream agents reading PLANET.md can discover all established regions via
SpecLite traversal rather than relying on named locations that may not exist
as individual files.

This node performs no LLM calls and makes no state mutations.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3.5) — planet-region citation integration.
"""

import logging
import re
from pathlib import Path

from lorelite.state import LoreLiteState
from lorelite.tools.filesystem import append_to_world_doc, planet_path

logger = logging.getLogger(__name__)


def _next_section_number(content: str) -> int:
    """Return the next available top-level section number for *content*."""
    max_num = 0
    for line in content.splitlines():
        match = re.match(r"^#\s+(\d+)\.", line)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return max_num + 1


async def run(state: LoreLiteState) -> dict:
    """LangGraph node for Phase 1.25 — Planet-Region Citation Integration.

    Appends a Regions section to PLANET.md listing SpecLite citations for
    every generated region file, making regions discoverable from the planet
    document without relying on names embedded in the Geography prose.

    Returns an empty dict — this node writes to the planet file on disk
    but does not mutate any state fields.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3.5).
    """
    region_files = state.get("region_files", [])
    if not region_files:
        logger.warning(
            "Phase 1.25: no region files in state — skipping planet-region integration"
        )
        return {}

    planet_rel = planet_path()          # "docs/world/PLANET.md"
    planet_abs = Path(planet_rel)

    if not planet_abs.exists():
        logger.warning(
            "Phase 1.25: PLANET.md not found at %s — skipping", planet_abs
        )
        return {}

    content = planet_abs.read_text(encoding="utf-8")
    section_num = _next_section_number(content)

    lines = [
        f"# {section_num}. Regions",
        "The following geographic regions have been established from the planet's geography:",
    ]
    for region_file in sorted(region_files):
        p = Path(region_file)
        try:
            # Produce a path relative to CWD, e.g. docs/world/locations/regions/NAME.md
            rel = p.relative_to(Path.cwd())
        except ValueError:
            rel = p
        lines.append(f"(!SpecLite, {rel})")

    section_content = "\n".join(lines) + "\n"
    append_to_world_doc(planet_rel, section_content)

    logger.info(
        "Phase 1.25: appended Regions section (§%d) to PLANET.md citing %d region(s)",
        section_num,
        len(region_files),
    )

    return {}
