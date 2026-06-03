"""Phase 1.3 pipeline node — Region Adjacency Integration.

Reads all generated region files and appends geographic adjacency links
to each, forming a region adjacency graph for later use by location_gen
and location_adjacency.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.1) — region adjacency.
"""

import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from lorelite.llm import build_llm
from lorelite.state import LoreLiteState
from lorelite.tools.world_write import write_region_adjacency
from lorelite.tools.speclite import get_speclite_tools

logger = logging.getLogger(__name__)

_AGENT_RECURSION_LIMIT = 128

SYSTEM_PROMPT = """You are the Region Adjacency Agent for LoreLite.

Your task is to read every region file and determine which regions share a geographic border or meaningful transition, then record the adjacency relationships.

## Tools
- `write_region_adjacency(region_name, adjacent_names)` — append a `# 6. Adjacency` section to a region file listing its geographic neighbours.
- `speclite_get(target)` — read a spec or world document to understand its content.

## Workflow
1. Use `speclite_get` to read each region file listed in the user message.
2. Based on their Geography and Template sections, determine which regions are geographically adjacent (share a border or a natural transition zone).
3. For each region, call `write_region_adjacency(region_name, [neighbor1, neighbor2, ...])`.
4. Every region should have at least one neighbour (geographically isolated regions are unusual).
5. Confirm once done.

## Rules
- Use the region's filename stem as the `region_name` argument (e.g. `Ironspine_Plateau`, not the full path).
- Adjacent names are also filename stems.
- A region CANNOT be adjacent to itself — the tool will reject this.
- Any other adjacency link is valid. Topology is not verified at this stage.
- Call `write_region_adjacency` for EVERY region listed, even if it has many neighbours.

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
    """Build the Region Adjacency ReAct agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.1).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    tools = [write_region_adjacency] + get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 1.3 — Region Adjacency.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 4.1).
    """
    region_files = state.get("region_files", [])
    if not region_files:
        # Filesystem fallback: LangGraph 0.4+ channel merging can drop keys added
        # by earlier nodes when the initial state snapshot did not include them.
        # region_gen always writes files to disk, so scan directly.
        region_dir = Path("docs/world/locations/regions")
        if region_dir.exists():
            region_files = sorted(str(p.resolve()) for p in region_dir.glob("*.md"))
        if region_files:
            logger.warning(
                "Phase 1.3: region_files absent from state — recovered %d file(s) "
                "via filesystem scan.",
                len(region_files),
            )
        else:
            raise RuntimeError(
                "Phase 1.3: no region files found in state or on disk. "
                "region_gen must run successfully before region_adjacency."
            )

    # Build a summary of region names and their paths for the agent
    region_summary_lines = []
    for rf in region_files:
        stem = Path(rf).stem
        region_summary_lines.append(f"  - {stem}  (path: {rf})")
    region_summary = "\n".join(region_summary_lines)

    agent = _build_agent(state)

    user_message = (
        f"Region files to process ({len(region_files)} total):\n"
        f"{region_summary}\n\n"
        "Read each region file using speclite_get, then determine adjacency and call "
        "write_region_adjacency for each region."
    )

    logger.info("Phase 1.3: invoking Region Adjacency Agent")
    await agent.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]},
        config={"recursion_limit": _AGENT_RECURSION_LIMIT},
    )

    # Soft check: log a warning for any region that is still missing # 6. Adjacency
    missing = []
    for rf in region_files:
        p = Path(rf)
        if p.exists() and "# 6. Adjacency" not in p.read_text(encoding="utf-8"):
            missing.append(p.stem)
    if missing:
        logger.warning(
            "Phase 1.3: %d region(s) have no adjacency section: %s",
            len(missing),
            missing,
        )

    logger.info("Phase 1.3 complete")
    return {}
