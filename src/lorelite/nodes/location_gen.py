"""Phase 1.4 pipeline node — World Architect (Location Phase).

Generates natural location files. Runs after region_gen and region_adjacency
so region context is available for location placement.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 5) — natural locations.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.1) — natural location schema.
"""

import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from lorelite.llm import build_llm
from lorelite.state import LoreLiteState
from lorelite.tools.world_write import write_natural_location

logger = logging.getLogger(__name__)

# Each write = ~2 steps (LLM + tool). 256 locations + retries needs headroom.
_AGENT_RECURSION_LIMIT = 1024

SYSTEM_PROMPT = """You are the World Architect Agent for LoreLite (Location Phase).

Your task is to generate natural location files for the world.

## Tools
- `write_natural_location(name, content)` — save one location file to disk.

## Workflow
1. Review the planet geography and region list provided in the user message.
2. For each region, generate the number of locations indicated by its `location_count`.
3. Write each location immediately by calling `write_natural_location(name, content)`.
4. Confirm once done with a brief summary.

If a tool returns an ERROR, read the message carefully, fix the content, and call the tool again.

## Location file format (required for each)
```
# 1. Overview
[≤512 chars. Location type and key feature.]

# 2. Geography
[Terrain, elevation, waterways, notable landmarks.]
[MUST contain: (!SpecLite, docs/world/PLANET.md, 5)]
[MUST contain: (!SpecLite, docs/world/locations/regions/<RegionName>.md, 2) — at least one region citation]

# 3. Climate
[Temperature range, precipitation, seasons.]

# 4. Resources
[Available natural resources.]

# 5. Habitability
[Assessment of sapient settlement potential.]
```

## Rules
- Every document must start with `# 1. Overview` as the very first line — no blank lines before it.
- The body of section 1 must be ≤512 characters.
- EVERY location MUST include at least one region citation in section 2 using format:
  `(!SpecLite, docs/world/locations/regions/<RegionName>.md, 2)`
  Replace <RegionName> with the actual region filename stem (e.g. Ironspine_Plateau).
  The write tool will REJECT any location file missing this citation.
- Do not exceed max_locations total.
- Do NOT write a `# 6. Adjacency` section — that is added by a later step.
- Location names must be evocative compound identifiers grounded in geography — e.g. Emberveil_Caldera, Stonemarrow_Pass, Bleaktide_Shore.
- Names MUST NOT include definite or indefinite articles ("The", "A", "An") or prepositions ("Of", "From", "In", "At", "By", "To", "Upon", etc.). Bad examples: "The_Caldera", "Pass_Of_Stone", "Shore_Of_The_Tide".
- Do NOT output unstructured text or JSON — use only the tool to save documents.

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
    """Build the World Architect (Location Phase) ReAct agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 6).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    return create_react_agent(llm, [write_natural_location])


def _build_region_summary(region_files: list[str]) -> str:
    """Read region files and extract name + location_count for the agent prompt."""
    import re
    lines = []
    for rf in region_files:
        p = Path(rf)
        if not p.exists():
            continue
        content = p.read_text(encoding="utf-8")
        name = p.stem  # filename without .md
        count_match = re.search(r"location_count:\s*(\d+)", content)
        count = count_match.group(1) if count_match else "unknown"
        lines.append(f"  - {name}: location_count={count}")
    return "\n".join(lines) if lines else "  (no regions found)"


_MAX_LOCATION_ATTEMPTS = 3


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 1.4 — Location Generation.

    Retries up to _MAX_LOCATION_ATTEMPTS times if the agent produces 0 locations.
    Fails hard after all attempts are exhausted.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 5).
    """
    # --- Filesystem fallbacks -----------------------------------------------
    # LangGraph 0.4+ channel merging can drop keys added mid-run when the
    # initial state snapshot did not include them.  Both planet_file and
    # region_files fall into this category for new fields; scan disk directly
    # when state is missing them.

    planet_file = state.get("planet_file", "")
    if not planet_file:
        p = Path("docs/world/PLANET.md")
        if p.exists():
            planet_file = str(p.resolve())
            logger.warning(
                "Phase 1.4: planet_file absent from state — recovered via filesystem scan."
            )

    region_files = state.get("region_files", [])
    if not region_files:
        region_dir = Path("docs/world/locations/regions")
        if region_dir.exists():
            region_files = sorted(str(p.resolve()) for p in region_dir.glob("*.md"))
        if region_files:
            logger.warning(
                "Phase 1.4: region_files absent from state — recovered %d file(s) "
                "via filesystem scan.",
                len(region_files),
            )
        else:
            raise RuntimeError(
                "Phase 1.4: no region files found in state or on disk. "
                "region_gen must run successfully before location_gen."
            )

    # --- Retry loop ---------------------------------------------------------
    region_summary = _build_region_summary(region_files)

    user_message = (
        f"max_locations: {state['config']['max_locations']}\n\n"
        f"Planet file: {planet_file}\n\n"
        f"Regions (name: location_count):\n{region_summary}\n\n"
        "Generate natural locations now. Use the region names exactly as listed above "
        "when writing location citations. Write each location by calling "
        "write_natural_location(name, content)."
    )

    loc_dir = Path("docs/world/locations/natural")

    for attempt in range(1, _MAX_LOCATION_ATTEMPTS + 1):
        agent = _build_agent(state)
        logger.info(
            "Phase 1.4: invoking World Architect Agent (location phase) — attempt %d/%d",
            attempt,
            _MAX_LOCATION_ATTEMPTS,
        )
        await agent.ainvoke(
            {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]},
            config={"recursion_limit": _AGENT_RECURSION_LIMIT},
        )

        location_files = sorted(str(p.resolve()) for p in loc_dir.glob("*.md"))
        if location_files:
            logger.info(
                "Phase 1.4 complete: locations=%d (attempt %d/%d)",
                len(location_files),
                attempt,
                _MAX_LOCATION_ATTEMPTS,
            )
            return {"location_files": location_files}

        logger.warning(
            "Phase 1.4: attempt %d/%d produced 0 locations.",
            attempt,
            _MAX_LOCATION_ATTEMPTS,
        )

    raise RuntimeError(
        f"Phase 1.4: Location Agent produced 0 locations after "
        f"{_MAX_LOCATION_ATTEMPTS} attempts — check agent output above."
    )
