"""Phase 3.1 pipeline node — Character Lifecycle.

Generates per-character narrative Era sections for each active character,
grouped by species for batched LLM invocation.

This node produces ERA section data and organic birth/death proposals as
in-memory state — it performs NO filesystem writes.  All character file I/O
is deferred to the step_integration node (Phase 3.3f), which writes ERA
sections, new character files, and death records after synthesising the full
step narrative.

The agent MAY organically propose births or deaths in its narrative when
strongly motivated by story context, but this is not its primary role —
dedicated chance-gated accumulators handle probabilistic pressure signals.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3) — character lifecycle.
Implements (!SpecLite, docs/specs/AGENTS.md, 5) — Character Lifecycle Agent.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8) — lifecycle staging fields.
"""

import asyncio
import json
import logging

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools
from lorelite.json_utils import parse_json_robust

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Character Lifecycle Agent for LoreLite, a procedural world generation pipeline.

Your task is to write narrative Era sections for each active character during the current time step.

## Context Building
Use `speclite_get` to read:
- Each character's file (for their biography and recent actions).
- Species files (for cultural/political context).
- Location files referenced in character biographies (for geographic context).
- Other characters cited in a character's file (for relationship dynamics).
- The most recent completed timeline block, if any (for world state continuity).

IMPORTANT: When writing a character's Era section, look at the SpecLite citations in their file to find ASSOCIATED characters, locations, and species. These connections should influence the narrative you write.

## Era Section Format
For each character, produce an Era section in this format:

### {Character_Name}
#### Actions
What this character did during the time interval. Political moves, discoveries, battles, personal milestones, etc.

#### Relationships
Interactions with other characters. New alliances, rivalries, mentorships, betrayals. Reference other character files when relevant.

## Organic Births and Deaths
You MAY propose that a character gives birth to a notable heir, or that a character dies, ONLY if it is strongly motivated by the narrative context. This is NOT your primary role — do not force births or deaths. If you do include one:
- For births: include name, species, birth_year, birth_location, biography_sketch in the organic_births list.
- For deaths: include name, death_year, cause, final_summary in the organic_deaths list.

These are PROPOSALS — the integration agent (Phase 3.3f) decides whether to honour them.

## Output Format
Return your result as a JSON object with no markdown code fences:

{
  "era_sections": {
    "Character_Name": {
      "actions": "narrative text...",
      "relationships": "narrative text..."
    }
  },
  "organic_births": [],
  "organic_deaths": []
}

Write substantive, interconnected narratives. Characters who share locations or species should reference each other's activities.

## Notable Events from Previous Step
If `step_notable_events` is provided in the user prompt, it contains a summary of confirmed notable events from the previous time step. Read it to understand character deaths, births, and disasters that preceded the current step, and use this to inform your era-section narratives.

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

The response should contain a JSON object with keys:
- "era_sections": dict mapping character names to objects with "actions" and "relationships" strings
- "organic_births": list of objects with "name", "species", "birth_year", "birth_location", "biography_sketch" (may be empty)
- "organic_deaths": list of objects with "name", "death_year", "cause", "final_summary" (may be empty)

If the response already contains valid JSON, return it cleaned. If it contains JSON inside markdown code fences, extract it.

Return ONLY the JSON object, nothing else.

Agent response:
{response}
"""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 5).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


def _group_by_species(
    active_characters: list[str],
    character_files: dict[str, str],
    species_files: dict[str, str],
) -> dict[str, list[str]]:
    """Group active character names by their species.

    Falls back to reading the character file's Overview section to detect species.
    Characters whose species cannot be determined go into an 'Unknown' group.
    """
    from pathlib import Path

    groups: dict[str, list[str]] = {}
    species_names = sorted(species_files.keys(), key=len, reverse=True)

    for char_name in active_characters:
        char_path = character_files.get(char_name)
        species = "Unknown"
        if char_path and Path(char_path).exists():
            try:
                with open(char_path, "r", encoding="utf-8") as fh:
                    for line in fh:
                        if line.startswith("# 1. Overview"):
                            overview = next(fh, "")
                            for sp in species_names:
                                if sp in overview or sp.replace(" ", "_") in overview:
                                    species = sp
                                    break
                            break
            except Exception:
                pass
        groups.setdefault(species, []).append(char_name)

    return groups


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.1 — Character Lifecycle.

    Generates ERA section data and organic birth/death proposals for all
    active characters.  No filesystem writes are performed here.

    Returns a dict of state mutations:
        - _step_era_data: dict[str, dict]  (character name → ERA data)
        - _step_organic_births_pending: list[dict]
        - _step_organic_deaths_pending: list[dict]

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3).
    Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8).
    """
    agent = _build_agent(state)

    recent_blocks = (
        state.get("completed_blocks", [])[-3:]
        if state.get("completed_blocks")
        else []
    )

    character_files = dict(state.get("character_files", {}))
    active_characters = list(state.get("active_characters", []))

    species_batches = _group_by_species(
        active_characters, character_files, state.get("species_files", {})
    )

    all_era_data: dict[str, dict] = {}
    all_organic_births: list[dict] = []
    all_organic_deaths: list[dict] = []

    notable_events = state.get("step_notable_events", "")
    notable_block = (
        f"step_notable_events (previous step):\n{notable_events}\n"
        if notable_events else ""
    )
    limits = state["config"]["step_event_limits"]

    for species, batch_names in species_batches.items():
        if not batch_names:
            continue

        user_prompt = (
            f"current_year: {state['current_year']}\n"
            f"step_size: {state['config']['step_size']}\n"
            f"characters_in_this_batch: {json.dumps(batch_names)}\n"
            f"all_active_characters: {json.dumps(active_characters)}\n"
            f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
            f"recent_completed_blocks: {json.dumps(recent_blocks)}\n"
            f"organic_event_limits: if you propose organic births or deaths (not required), "
            f"limit them to {limits['character_min']}-{limits['character_max']} each per batch. "
            f"These are proposals for the integration agent — they are not guaranteed.\n\n"
            f"{notable_block}"
            "Use speclite_get to read each character's file, their species file, "
            "and any associated characters or locations before writing their Era sections."
        )

        logger.info(
            "Phase 3.1: invoking Character Lifecycle Agent for species '%s' "
            "with %d characters (year %d)",
            species,
            len(batch_names),
            state["current_year"],
        )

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
            raise RuntimeError("Character Lifecycle Agent returned no messages")
        raw_response = messages[-1].content

        extraction_llm = build_llm(state["config"], temperature=0.0)
        backoff_base = state["config"]["backoff_base_seconds"]
        data: dict = {}
        last_exc: Exception | None = None

        for attempt in range(3):
            if attempt > 0:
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
                    raise RuntimeError(
                        f"Phase 3.1 agent returned no messages on retry (species '{species}')"
                    )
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
                        "Phase 3.1 JSON parse failed for species '%s' (attempt %d/3): %s — retrying in %ds",
                        species, attempt + 1, exc, delay,
                    )
                    await asyncio.sleep(delay)
        else:
            raise RuntimeError(
                f"Phase 3.1 failed to produce valid JSON for species '{species}' after 3 attempts"
            ) from last_exc

        era_sections = data.get("era_sections", {})
        organic_births = data.get("organic_births", [])
        organic_deaths = data.get("organic_deaths", [])

        # Collect ERA data — keyed by character name
        for char_name, sections in era_sections.items():
            if char_name not in character_files:
                logger.warning(
                    "Character '%s' not found in character_files; skipping era section",
                    char_name,
                )
                continue
            all_era_data[char_name] = {
                "actions": sections.get("actions", ""),
                "relationships": sections.get("relationships", ""),
                "species": species,
            }
            logger.info("Phase 3.1: staged ERA data for character '%s'", char_name)

        all_organic_births.extend(organic_births)
        all_organic_deaths.extend(organic_deaths)

    # Apply per-step caps to organic proposals
    if len(all_organic_births) > limits["character_max"]:
        logger.info(
            "Phase 3.1: capping organic birth proposals from %d to %d",
            len(all_organic_births), limits["character_max"],
        )
        all_organic_births = all_organic_births[:limits["character_max"]]
    if len(all_organic_deaths) > limits["character_max"]:
        logger.info(
            "Phase 3.1: capping organic death proposals from %d to %d",
            len(all_organic_deaths), limits["character_max"],
        )
        all_organic_deaths = all_organic_deaths[:limits["character_max"]]

    logger.info(
        "Phase 3.1 complete: staged ERA data for %d characters, "
        "%d birth proposals, %d death proposals (year %d)",
        len(all_era_data),
        len(all_organic_births),
        len(all_organic_deaths),
        state["current_year"],
    )

    return {
        "_step_era_data": all_era_data,
        "_step_organic_births_pending": all_organic_births,
        "_step_organic_deaths_pending": all_organic_deaths,
    }
