"""Phase 2 pipeline node — Narrative Seed.

Generates INIT species files and ongoing species files from the world created in Phase 1.

Implements (!SpecLite, docs/specs/SEED_NARRATIVE.md, 2) — year zero canon.
Implements (!SpecLite, docs/specs/SEED_NARRATIVE.md, 3) — species initialization.
Implements (!SpecLite, docs/specs/SEED_NARRATIVE.md, 4) — agent behavior.
Implements (!SpecLite, docs/specs/AGENTS.md, 4) — Narrative Seed Agent.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.1) — INIT file format.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.2) — ongoing species format.
"""

import json
import asyncio
import logging

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools
from lorelite.tools.filesystem import (
    write_world_doc,
    species_init_path,
    species_path,
)
from lorelite.json_utils import parse_json_robust

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Narrative Seed Agent for LoreLite, a procedural world generation pipeline.

Your task is to define the mortal species and establish canonical year zero.

## Input Context
You have access to SpecLite tools (`speclite_get`) to read the world documents.
You will be told which files to read. Use `speclite_get` to read them before designing species.

Read the following files for context:
- `docs/world/PLANET.md` — world cosmology, geography, climate.
- Each natural location file listed — terrain, resources, habitability.

## Step 1: Design Species
Design mortal species whose origins are consistent with the world's cosmology:
- Scientific worlds: species evolved naturally.
- Magical worlds: species shaped by ambient magic or ley lines.
- Divine worlds: species created by deities.
- Other cosmologies: follow the rules the world establishes.

For each species, provide:
- Name and any alternate names.
- Origin story grounded in the planet's cosmology.
- Physical description and distinguishing traits.
- Initial population (concrete number) and distribution across locations.
- Growth capacity (expanding, stable, declining).
- Inter-species awareness based on geographic proximity.
- Culture: social structure, technology level, beliefs, language.

Typical range is 3-8 species, but you may produce more or fewer based on world complexity.

## Step 2: Generate INIT Files
For each species, produce an INIT file with these exact sections:
```
# 1. Overview              — ≤512 chars. Species name and defining trait.
# 2. Origin                — How the species came to be (respects world cosmology).
# 3. Physical Description  — Physiology, distinguishing features, lifespan range.
# 4. Population            — Year-zero population count and distribution by location.
# 5. Culture               — Social structure, technology level, beliefs, language.
# 6. Relationships         — Awareness of and relations with other species.
```

Required citations:
- Section 2 (Origin) MUST cite PLANET.md: `(!SpecLite, docs/world/PLANET.md, 2)`
- Section 4 (Population) MUST cite each occupied location file.

## Step 3: Generate Ongoing Species Files
For each species, produce an ongoing species file with these exact sections:
```
# 1. Overview              — ≤512 chars. Current state summary.
# 2. Founding              — Reference to INIT file. Year-zero snapshot.
```

Required citations:
- Section 2 (Founding) MUST cite the INIT file: `(!SpecLite, docs/world/species/INIT_<SPECIES>.md)`

## Output Format
Return your result as a single JSON object with no markdown code fences around it:

{
  "species": [
    {
      "name": "Humans",
      "init_content": "# 1. Overview\\n...",
      "ongoing_content": "# 1. Overview\\n..."
    },
    ...
  ]
}

The `name` is used for filenames. `init_content` is the full markdown for INIT_<name>.md. `ongoing_content` is the full markdown for <name>.md.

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

_EXTRACTION_PROMPT = """The following text is an AI agent's response. Extract the structured JSON data from it.

The response should contain a JSON object with key:
- "species": list of objects, each with:
  - "name": string (species identifier for filenames)
  - "init_content": string (full markdown for INIT file)
  - "ongoing_content": string (full markdown for ongoing species file)

If the response already contains valid JSON, return it cleaned. If it contains JSON inside markdown code fences, extract it. If it is missing fields, infer them or use empty defaults.

Return ONLY the JSON object, nothing else.

Agent response:
{response}
"""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 4).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 2 — Seed Narrative.

    Returns a dict of state mutations:
        - species_files: dict[str, str]
        - current_year: int
        - active_characters: list
        - step_index: int
        - block_index: int

    Implements (!SpecLite, docs/specs/SEED_NARRATIVE.md, 2).
    """
    agent = _build_agent(state)

    # Build the list of files for the agent to read
    file_list = [state["planet_file"]]
    file_list.extend(state.get("location_files", []))

    existing_species = dict(state.get("species_files", {}))

    user_prompt_parts = [
        f"cosmology_prompt: {state['config']['cosmology_prompt']}",
        "",
        "Read these files for context before designing species:",
        *(f"- {p}" for p in file_list),
    ]

    if existing_species:
        user_prompt_parts.extend([
            "",
            "The following species already exist in this world — do NOT recreate them; "
            "only design additional species if the world demands them:",
            *(f"- {name}" for name in sorted(existing_species.keys())),
        ])

    user_prompt = "\n".join(user_prompt_parts)

    logger.info("Phase 2: invoking Narrative Seed Agent")
    agent_result = await agent.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_prompt)]}
    )

    messages = agent_result.get("messages", [])
    if not messages:
        raise RuntimeError("Narrative Seed Agent returned no messages")
    raw_response = messages[-1].content

    extraction_llm = build_llm(state["config"], temperature=0.0)
    backoff_base = state["config"]["backoff_base_seconds"]
    data: dict = {}
    last_exc: Exception | None = None

    for attempt in range(3):
        if attempt > 0:
            # Rebuild the agent fresh and re-invoke for a clean retry
            agent = _build_agent(state)
            agent_result = await agent.ainvoke(
                {
                    "messages": [
                        SystemMessage(content=SYSTEM_PROMPT),
                        HumanMessage(content=user_prompt),
                    ]
                }
            )
            messages = agent_result.get("messages", [])
            if not messages:
                raise RuntimeError("Phase 2 agent returned no messages on retry")
            raw_response = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACTION_PROMPT.format(response=raw_response))]
            )
            extracted_text = extraction_result.content
            data = parse_json_robust(extracted_text)
            break
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Phase 2 JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            f"Phase 2 failed to produce valid JSON after 3 attempts"
        ) from last_exc

    species_list = data.get("species", [])
    if not species_list:
        raise RuntimeError("Phase 2 output missing 'species' field or empty list")

    # Start with any pre-existing species discovered during pre-flight.
    species_files: dict[str, str] = dict(existing_species)

    for spec in species_list:
        name = spec.get("name", "")
        init_content = spec.get("init_content", "")
        ongoing_content = spec.get("ongoing_content", "")

        if not name or not init_content or not ongoing_content:
            logger.warning("Skipping species with missing name, init, or ongoing content")
            continue

        # Skip species that already exist on disk; preserve the existing file.
        if name in species_files:
            logger.info(
                "Species '%s' already exists (from pre-flight discovery); skipping overwrite",
                name,
            )
            continue

        init_path = species_init_path(name)
        ongoing_path = species_path(name)

        init_abs = write_world_doc(init_path, init_content)
        ongoing_abs = write_world_doc(ongoing_path, ongoing_content)

        species_files[name] = ongoing_abs
        logger.info("Wrote INIT and ongoing files for species '%s'", name)

    return {
        "species_files": species_files,
        "current_year": 0,
        "active_characters": [],
        "step_index": 0,
        "block_index": 0,
    }
