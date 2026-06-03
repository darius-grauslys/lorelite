"""Phase 1.1 pipeline node — World Architect (Planet Phase).

Generates PLANET.md only. Region and location generation are handled by
subsequent nodes.

Implements (!SpecLite, docs/specs/WORLD_GEN.md, 2) — world formation.
Implements (!SpecLite, docs/specs/WORLD_GEN.md, 6) — agent behaviour.
Implements (!SpecLite, docs/specs/AGENTS.md, 3) — World Architect Agent.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 3) — PLANET.md format.
"""

import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from lorelite.llm import build_llm
from lorelite.state import LoreLiteState
from lorelite.tools.filesystem import ensure_world_dirs
from lorelite.tools.world_write import write_planet

logger = logging.getLogger(__name__)

# Planet-only = 1 file, ~2 steps + retries.
_AGENT_RECURSION_LIMIT = 32

SYSTEM_PROMPT = """You are the World Architect Agent for LoreLite, a procedural world generation pipeline.

Your task is to create the foundational planet document by calling the provided tool to persist it.

## Tools
- `write_planet(content)` — save PLANET.md to disk.

## Workflow
1. **Choose cosmology** — select Scientific, Magical, Divine, or Other based on the cosmology_prompt.
2. **Write PLANET.md** — generate the full content then immediately call `write_planet(content)`.
3. **Confirm** — once done, briefly summarise the planet you created.

If the tool returns an ERROR, read the message carefully, fix the content, and call the tool again.

## PLANET.md format (required)
```
# 1. Overview
[≤512 chars. World name and one-sentence description.]

# 2. Cosmology
[How and why the world exists. State the cosmology type explicitly.]

# 3. Physical Properties
[Size, gravity, atmosphere, hydrosphere, celestial bodies.]

# 4. Climate Systems
[Seasons, weather patterns, climate zones.]

# 5. Geography
[Describe the planet's geographic character: landmass distribution, ocean
coverage, major terrain types (mountain belts, desert zones, forest coverage,
volcanic regions, polar ice), and dominant climate zones. Be thorough.
DO NOT name any specific locations, regions, or settlements here — these
are created by downstream pipeline steps. Describe geographic CHARACTER
only. Good: "vast volcanic mountain ranges dominating the northern hemisphere".
Bad: "The Ironspire Mountains in the north".]


# 6. World Phenomena
[Unique setting-specific features.]
```

## Rules
- The document must start with `# 1. Overview` as the very first line — no blank lines before it.
- The body of section 1 must be ≤512 characters.
- Do NOT output unstructured text or JSON — use only the tool to save the document.
- Do NOT name any specific locations, regions, or settlements in PLANET.md. The Geography section must describe terrain character and distribution only. Named places are created by `region_gen` and `location_gen` in subsequent steps.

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
    """Build the World Architect (Planet Phase) ReAct agent.

    Implements (!SpecLite, docs/specs/AGENTS.md, 3).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    from lorelite.tools.world_write import write_planet
    return create_react_agent(llm, [write_planet])


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 1.1 — Planet Generation.

    Implements (!SpecLite, docs/specs/WORLD_GEN.md, 2).
    """
    ensure_world_dirs()

    agent = _build_agent(state)

    user_message = (
        f"cosmology_prompt: {state['config']['cosmology_prompt']}\n\n"
        "Begin now. Write PLANET.md."
    )

    logger.info("Phase 1.1: invoking World Architect Agent (planet phase)")
    await agent.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]},
        config={"recursion_limit": _AGENT_RECURSION_LIMIT},
    )

    planet_p = Path("docs/world/PLANET.md")
    if not planet_p.exists():
        raise RuntimeError(
            "World Architect Agent did not write PLANET.md — check agent output above."
        )
    planet_file = str(planet_p.resolve())

    logger.info("Phase 1.1 complete: planet=%s", planet_file)

    return {
        "planet_file": planet_file,
        "current_year": 0,
    }
