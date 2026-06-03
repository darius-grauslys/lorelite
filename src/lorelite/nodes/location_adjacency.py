"""Phase 1.5 pipeline node — Location Adjacency Integration.

Reads all generated natural location files and appends geographic adjacency
links to each, using region membership and the region adjacency graph as
geographic context.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.2) — location adjacency.
"""

import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from lorelite.llm import build_llm
from lorelite.state import LoreLiteState
from lorelite.tools.world_write import write_location_adjacency
from lorelite.tools.speclite import get_speclite_tools

logger = logging.getLogger(__name__)

_AGENT_RECURSION_LIMIT = 1024

SYSTEM_PROMPT = """You are the Location Adjacency Agent for LoreLite.

Your task is to read every natural location file and determine which locations are geographically adjacent to each other, then record those relationships.

## Tools
- `write_location_adjacency(location_name, adjacent_names)` — append a `# 6. Adjacency` section to a location file listing its geographic neighbours.
- `speclite_get(target)` — read a spec or world document.

## Workflow
1. Use `speclite_get` to read the region files so you understand the region adjacency graph (which regions border which).
2. Use `speclite_get` to read each location file to understand its region membership (look for `(!SpecLite, docs/world/locations/regions/...` citations in Geography).
3. Determine location adjacency:
   - Locations in the same region are candidates for adjacency.
   - Locations in regions that are adjacent (as per the region adjacency graph) are also candidates.
   - Use geographic descriptions (terrain type, waterways, elevation) to decide which specifically are adjacent.
4. For each location, call `write_location_adjacency(location_name, [neighbor1, neighbor2, ...])`.
5. Confirm once done.

## Rules
- Use the location's filename stem as the `location_name` argument (e.g. `Crimson_Desert`, not the full path).
- Adjacent names are also filename stems.
- A location CANNOT be adjacent to itself — the tool will reject this.
- Any other adjacency link is valid. Topology is not verified at this stage.
- You do not need to call `write_location_adjacency` for locations with zero neighbours, but try to connect most locations to at least one other.
- Process all locations listed in the user message.

## Pipeline Rules
- NEVER create test files, example files, sample files, or placeholder documents.
  Every file you write must be a genuine world document that belongs in the final
  generated world. Do not write files whose names begin with "test_", "example_",
  "sample_", "temp_", or any similar placeholder prefix.
- Write only the documents the task explicitly requires. Do not invent extra files
  beyond the task scope.

## World File Paths
When citing or reading world documents with speclite_get, use EXACTLY these path patterns:
- Planet:                  docs/world/PLANET.md
- Natural locations:       docs/world/locations/natural/<NAME>.md
- Constructed locations:   docs/world/locations/constructed/<NAME>.md
- Regions:                 docs/world/locations/regions/<NAME>.md
- Species (ongoing):       docs/world/species/<NAME>.md
- Species (year-zero):     docs/world/species/INIT_<NAME>.md
- Characters:              docs/world/characters/<NAME>.md
- Timeline blocks:         docs/world/history/YEAR_XXXX_YYYY.md

Replace <NAME> with the exact file-safe name (spaces → underscores, no special characters).
"""


def _build_agent(state: LoreLiteState):
    """Build the Location Adjacency ReAct agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.2).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    tools = [write_location_adjacency] + get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 1.5 — Location Adjacency.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.2).
    """
    # --- Filesystem fallbacks -----------------------------------------------
    location_files = state.get("location_files", [])
    if not location_files:
        loc_dir = Path("docs/world/locations/natural")
        if loc_dir.exists():
            location_files = sorted(str(p.resolve()) for p in loc_dir.glob("*.md"))
        if location_files:
            logger.warning(
                "Phase 1.5: location_files absent from state — recovered %d file(s) "
                "via filesystem scan.",
                len(location_files),
            )
        else:
            raise RuntimeError(
                "Phase 1.5: no location files found in state or on disk. "
                "location_gen must run successfully before location_adjacency."
            )

    region_files = state.get("region_files", [])
    if not region_files:
        region_dir = Path("docs/world/locations/regions")
        if region_dir.exists():
            region_files = sorted(str(p.resolve()) for p in region_dir.glob("*.md"))
        if region_files:
            logger.warning(
                "Phase 1.5: region_files absent from state — recovered %d file(s) "
                "via filesystem scan.",
                len(region_files),
            )

    # Build a concise list of location stems and region stems for the agent
    location_names = [Path(lf).stem for lf in location_files]
    region_names = [Path(rf).stem for rf in region_files]

    location_list = "\n".join(f"  - {n}" for n in location_names)
    region_list = "\n".join(f"  - {n}" for n in region_names)

    agent = _build_agent(state)

    user_message = (
        f"Natural locations to process ({len(location_files)} total):\n"
        f"{location_list}\n\n"
        f"Region files for context ({len(region_files)} total):\n"
        f"{region_list}\n\n"
        "Use speclite_get to read the region files and understand which regions are adjacent. "
        "Then use speclite_get to read each location file to find its region membership. "
        "Finally, call write_location_adjacency for each location with its geographic neighbours."
    )

    logger.info("Phase 1.5: invoking Location Adjacency Agent")
    await agent.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]},
        config={"recursion_limit": _AGENT_RECURSION_LIMIT},
    )

    # Soft check: log a warning for any location still missing # 6. Adjacency
    missing = []
    for lf in location_files:
        p = Path(lf)
        if p.exists() and "# 6. Adjacency" not in p.read_text(encoding="utf-8"):
            missing.append(p.stem)
    if missing:
        logger.warning(
            "Phase 1.5: %d location(s) have no adjacency section: %s",
            len(missing),
            missing,
        )

    logger.info("Phase 1.5 complete")
    return {}
