"""Phase 3.3b pipeline node — Natural Events Generator.

Spawns _alloc_natural_count ReAct agents in parallel, each generating
exactly one natural (geological, meteorological, ecological, astronomical)
event for the current time step.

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
# System prompts
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are generating exactly ONE natural event for the LoreLite world during the current time step.

Natural events arise from the planet's physical systems:
- Geological: earthquakes, volcanic eruptions, tsunamis, land shifts.
- Meteorological: hurricanes, droughts, floods, ice storms.
- Ecological: plagues, animal migrations, crop blights, species extinction events.
- Astronomical: meteor impacts, eclipses, solar flares.

Use `speclite_get` to read PLANET.md (for geology/climate/cosmology) and any relevant location files before generating your event.

Return a single JSON object with these fields (no markdown code fences):
{
  "year": <integer within [current_year, current_year + step_size)>,
  "location": "<name of a natural location>",
  "event_type": "natural",
  "description": "<narrative description, 2-4 sentences>",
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
- AVOID choosing locations which have already been chosen for this current time step.

## World File Paths
- Planet:                  docs/world/PLANET.md
- Natural locations:       docs/world/locations/natural/<NAME>.md
- Species:                 docs/world/species/<NAME>.md
- Characters:              docs/world/characters/<NAME>.md

Replace <NAME> with the exact file-safe name (spaces → underscores).
"""

_EXTRACTION_PROMPT = """The following text is an AI agent's response. Extract the single natural event JSON object from it.

The object must have: "year", "location", "event_type", "description", "affected_species", "affected_characters".
If fields are missing, use sensible defaults (empty lists for array fields).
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
    """Generate a single natural event via a dedicated ReAct agent."""
    agent = _build_agent(state)
    user_prompt = (
        f"current_year: {state['current_year']}\n"
        f"step_size: {state['config']['step_size']}\n"
        f"location_files: {json.dumps(state.get('location_files', []))}\n"
        f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
        f"active_characters: {json.dumps(state.get('active_characters', []))}\n"
        f"step_notable_events: {state.get('step_notable_events', '')}\n"
        f"event_index: {agent_index + 1} of {state.get('_alloc_natural_count', 1)}"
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
        raise RuntimeError("Natural event agent returned no messages")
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
                raise RuntimeError("Natural event agent returned no messages on retry")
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
                    "Natural event JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)

    raise RuntimeError(
        "Natural event failed to produce valid JSON after 3 attempts"
    ) from last_exc


# ---------------------------------------------------------------------------
# Main node
# ---------------------------------------------------------------------------

async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.3b — Natural Events Generator.

    Returns a dict of state mutation:
        - _gen_natural_events: list[dict]
    """
    n = state.get("_alloc_natural_count", 0)
    if n == 0:
        logger.info("Phase 3.3b: 0 natural events allocated, skipping")
        return {"_gen_natural_events": []}

    results = await asyncio.gather(
        *[_generate_one_event(state, i) for i in range(n)],
        return_exceptions=True,
    )

    events: list[dict] = []
    for result in results:
        if isinstance(result, Exception):
            logger.warning("Natural event generation failed: %s", result)
        else:
            events.append(result)

    logger.info("Phase 3.3b: generated %d natural events", len(events))
    return {"_gen_natural_events": events}
