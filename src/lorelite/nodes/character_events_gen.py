"""Phase 3.3d pipeline node — Character Events Generator.

Spawns _alloc_character_count ReAct agents in parallel, each generating
exactly one character-driven historical event for the current time step.
If active_characters is empty, returns an empty list immediately.

Character events represent meaningful actions, decisions, alliances,
discoveries, or accomplishments by named characters — things they DO,
not their creation or death.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) — events timeline.
Implements (!SpecLite, docs/specs/AGENTS.md, 7) — Event Timeline Agent.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6) — event fan-out scratch fields.
"""

import json
import asyncio
import logging

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm, build_events_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools
from lorelite.json_utils import parse_json_robust

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are generating exactly ONE character-driven historical event for the LoreLite world during the current time step.

Choose ONE character from the active_characters list provided in the user prompt. Generate a meaningful event where that character takes action, makes a decision, forms an alliance, makes a discovery, achieves something, or is betrayed/challenged.

Use `speclite_get` to read the chosen character's file and any relevant location or species files before generating your event.

The event should feel historically significant — something that would be recorded in chronicles. It should be consistent with:
- The character's species, background, and previously established biography.
- The current state of the world.
- The time period (use a year within the current step range).

Return a single JSON object with these fields (no markdown code fences):
{
  "year": <integer within [current_year, current_year + step_size)>,
  "location": "<name of a location where this event occurs>",
  "event_type": "character",
  "character": "<name of the primary character — must be from active_characters>",
  "description": "<narrative description of what the character did, 2-4 sentences>",
  "affected_species": ["<species name>", ...],
  "affected_characters": ["<character name>", ...]
}

## Pipeline Rules
- NEVER create test files, example files, sample files, or placeholder documents.
  Every file you write must be a genuine world document that belongs in the final
  generated world. Do not write files whose names begin with "test_", "example_",
  "sample_", "temp_", or any similar placeholder prefix.
- Write only the documents the task explicitly requires. Do not invent extra files
  beyond the task scope.

## World File Paths
- Planet:                  docs/world/PLANET.md
- Natural locations:       docs/world/locations/natural/<NAME>.md
- Constructed locations:   docs/world/locations/constructed/<NAME>.md
- Species:                 docs/world/species/<NAME>.md
- Characters:              docs/world/characters/<NAME>.md

Replace <NAME> with the exact file-safe name (spaces → underscores).
"""

_EXTRACTION_PROMPT = """The following text is an AI agent's response. Extract the single character event JSON object from it.

The object must have: "year", "location", "event_type", "character", "description", "affected_species", "affected_characters".
"event_type" must be "character". If "character" is missing, infer it from the description.
If array fields are missing, use empty lists.
Return ONLY the JSON object, nothing else.

Agent response:
{response}
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent using the events_model (cheap/fast).

    Implements (!SpecLite, docs/specs/CONFIG.md, 5.5).
    """
    llm = build_events_llm(state["config"], temperature=state["config"]["temperature"])
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def _generate_one_event(state: LoreLiteState, agent_index: int) -> dict:
    """Spawn a single ReAct agent to generate one character event.

    Uses 3-attempt retry with exponential backoff for JSON extraction.
    """
    agent = _build_agent(state)

    user_prompt = (
        f"current_year: {state['current_year']}\n"
        f"step_size: {state['config']['step_size']}\n"
        f"active_characters: {json.dumps(state.get('active_characters', []))}\n"
        f"location_files: {json.dumps(state.get('location_files', []))}\n"
        f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
        f"step_notable_events: {state.get('step_notable_events', '')}\n"
        f"event_index: {agent_index + 1} of {state.get('_alloc_character_count', 1)}\n\n"
        "Choose a character from active_characters and generate one historically significant event.\n"
        "Use speclite_get to read the character's file before writing the event."
    )

    agent_result = await agent.ainvoke(
        {
            "messages": [
                SystemMessage(content=_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]
        }
    )
    messages = agent_result.get("messages", [])
    if not messages:
        raise RuntimeError("Character event agent returned no messages")
    raw_response = messages[-1].content

    extraction_llm = build_events_llm(state["config"], temperature=0.0)
    backoff_base = state["config"]["backoff_base_seconds"]
    last_exc: Exception | None = None

    for attempt in range(3):
        if attempt > 0:
            agent = _build_agent(state)
            agent_result = await agent.ainvoke(
                {
                    "messages": [
                        SystemMessage(content=_SYSTEM_PROMPT),
                        HumanMessage(content=user_prompt),
                    ]
                }
            )
            messages = agent_result.get("messages", [])
            if not messages:
                raise RuntimeError("Character event agent returned no messages on retry")
            raw_response = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACTION_PROMPT.format(response=raw_response))]
            )
            extracted_text = extraction_result.content
            return parse_json_robust(extracted_text)
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Character event JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)

    raise RuntimeError(
        "Character event failed to produce valid JSON after 3 attempts"
    ) from last_exc


# ---------------------------------------------------------------------------
# Main node
# ---------------------------------------------------------------------------

async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.3d — Character Events Generator.

    Returns a dict of state mutation:
        - _gen_character_events: list[dict]
    """
    if not state.get("active_characters", []):
        logger.info(
            "Phase 3.3d: no active characters — skipping character event generation"
        )
        return {"_gen_character_events": []}

    n = state.get("_alloc_character_count", 0)
    if n == 0:
        logger.info("Phase 3.3d: 0 character events allocated, skipping")
        return {"_gen_character_events": []}

    results = await asyncio.gather(
        *[_generate_one_event(state, i) for i in range(n)],
        return_exceptions=True,
    )

    events: list[dict] = []
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            logger.warning(
                "Phase 3.3d: character event %d/%d failed: %s",
                i + 1, n, result,
            )
            continue
        events.append(result)

    logger.info("Phase 3.3d: generated %d character events", len(events))
    return {"_gen_character_events": events}
