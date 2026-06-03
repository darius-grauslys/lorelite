"""Phase 1.2 pipeline node — World Architect (Region Phase).

Generates region files under docs/world/locations/regions/ using the
templates from docs/templates/regions/ and planet context from PLANET.md.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3) — region generation.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3) — region schema.
"""

import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from lorelite.llm import build_llm
from lorelite.state import LoreLiteState
from lorelite.tools.world_write import write_region

logger = logging.getLogger(__name__)

# Each write ≈ 2 steps. num_regions default 6, with retries = 64 is ample.
_AGENT_RECURSION_LIMIT = 64

SYSTEM_PROMPT = """You are the World Architect Agent for LoreLite (Region Phase).

Your task is to divide the planet into geographic regions by calling the provided tool.

## Tools
- `write_region(name, content)` — save one region file to disk.

## Workflow
1. Review the planet geography (`# 5. Geography`) from the PLANET.md path provided.
2. Review the available region templates listed in the user message.
3. Create exactly `num_regions` regions (or close to it). Every template listed MUST be used at least once.
4. Write each region immediately by calling `write_region(name, content)`.
5. Confirm once all regions are written.

If a tool returns an ERROR, read the message carefully, fix the content, and call the tool again.

## Region file format (required for each)
```
# 1. Overview
[≤512 chars. Region name, dominant type (land or water), key characteristic.]

# 2. Geography
[Physical description: terrain/water character, extent, notable features.]
[MUST contain: (!SpecLite, docs/world/PLANET.md, 5)]

# 3. Template
[MUST contain EXACTLY ONE of:]
  (!SpecLite, docs/templates/regions/LAND_MASS.md)
  (!SpecLite, docs/templates/regions/WATER_MASS.md)

# 4. Climate
[Temperature range, precipitation, dominant weather patterns.]

# 5. Location Quota
location_count: N
[N = number of natural locations that will be placed in this region. Positive integer.]
```

## CRITICAL Rules
- EVERY region must have EXACTLY ONE template citation in section 3 — either LAND_MASS.md or WATER_MASS.md. The write tool REJECTS documents with zero or more than one template citation.
- EVERY region must have `location_count: N` in section 5. The write tool REJECTS documents without it.
- Every template listed by the user MUST be used by at least one region.
- Do NOT write `# 6. Adjacency` — that section is appended by a later step.
- Names must be evocative compound identifiers — e.g. Ironspine_Plateau, Sanguine_Sea, Ashen_Reaches, Bloodtide_Reach, Ashveil_Deep.
- Names MUST NOT include definite or indefinite articles ("The", "A", "An") or prepositions ("Of", "From", "In", "At", "By", "To", "Upon", etc.). Bad examples: "The_Ironspine", "Valley_Of_Ash", "Shore_Of_The_Sea".
- Documents must start with `# 1. Overview` as the very first line — no blank lines before it.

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
    """Build the World Architect (Region Phase) ReAct agent.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    return create_react_agent(llm, [write_region])


def _list_templates() -> list[str]:
    """Return template filenames found under docs/templates/regions/."""
    template_dir = Path("docs/templates/regions")
    if not template_dir.exists():
        return []
    return sorted(p.name for p in template_dir.glob("*.md"))


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 1.2 — Region Generation.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3).
    """
    agent = _build_agent(state)

    templates = _list_templates()
    template_list = "\n".join(f"  - {t}" for t in templates) if templates else "  (none found)"

    user_message = (
        f"num_regions: {state['config']['num_regions']}\n"
        f"max_locations: {state['config']['max_locations']}\n\n"
        f"PLANET.md path: {state['planet_file']}\n\n"
        f"Available templates (ALL must be used at least once):\n{template_list}\n\n"
        "Distribute the total location budget across regions proportionally to their geographic scale. "
        "The sum of all location_count values should be a reasonable fraction of max_locations "
        "(aim for 20-80 locations total across all regions unless the planet warrants more). "
        "Generate the regions now."
    )

    logger.info("Phase 1.2: invoking World Architect Agent (region phase)")
    await agent.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]},
        config={"recursion_limit": _AGENT_RECURSION_LIMIT},
    )

    # Collect results
    region_dir = Path("docs/world/locations/regions")
    region_files = sorted(str(p.resolve()) for p in region_dir.glob("*.md"))

    if not region_files:
        raise RuntimeError(
            "Region Agent did not write any region files — check agent output above."
        )

    # Validate: every template must be cited by at least one region
    _validate_template_coverage(templates, region_dir)

    logger.info("Phase 1.2 complete: regions=%d", len(region_files))

    return {
        "region_files": region_files,
    }


def _validate_template_coverage(templates: list[str], region_dir: Path) -> None:
    """Raise RuntimeError if any template has no region citing it.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 3.3).
    """
    if not templates:
        return

    # Build a map: template_filename -> count of regions citing it
    coverage: dict[str, int] = {t: 0 for t in templates}
    for region_file in region_dir.glob("*.md"):
        content = region_file.read_text(encoding="utf-8")
        for template in templates:
            if f"docs/templates/regions/{template}" in content:
                coverage[template] += 1

    uncited = [t for t, count in coverage.items() if count == 0]
    if uncited:
        raise RuntimeError(
            f"Region generation incomplete: the following templates were not used by any region: "
            f"{uncited}. At least one region must cite each template."
        )
