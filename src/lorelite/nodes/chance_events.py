"""Phase 3.0 pipeline node — Chance Events.

Ticks all chance accumulators each time step.

- **Disasters** (natural / supernatural): when the accumulator fires, a
  dedicated LLM sub-agent generates the event narrative immediately.
- **Character creation / death**: when those accumulators fire, a pressure
  signal integer is incremented in state.  No LLM agent is invoked here.
  The step_integration node (Phase 3.3f) reads these signals and decides how
  to act on them when synthesising the final step narrative.

This node performs no filesystem writes.  All character file I/O occurs
exclusively in step_integration.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) — chance accumulator mechanics.
Implements (!SpecLite, docs/specs/AGENTS.md, 5B) — Chance Events Agent.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.7) — chance pressure signal fields.
"""

import json
import asyncio
import logging

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState
from lorelite.chance import tick_accumulators
from lorelite.tools.speclite import get_speclite_tools
from lorelite.json_utils import parse_json_robust

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompts — disasters only
# ---------------------------------------------------------------------------

_DISASTER_PROMPT_TEMPLATE = """You are generating a {event_type} disaster at {scope} scale for the LoreLite world.

A probabilistic event has determined that a {scope}-scale {event_type} disaster occurs during this time step.

Use `speclite_get` to read PLANET.md (for geology/cosmology), location files, and species files.

{scope_guidance}

Generate ONE event with:
- year: integer within [current_year, current_year + step_size)
- location: name of the primary affected natural location
- event_type: "{event_type_value}"
- scope: "{scope}"
- description: detailed narrative description (3-5 sentences)
- affected_species: list of species names impacted
- affected_characters: list of active character names impacted (check active_characters list)

Return a JSON object with these fields. No markdown code fences.

## Notable Events from Previous Step
If `step_notable_events` is provided in the user prompt, it contains a summary of notable events (births, deaths, disasters) from the previous time step — read it to understand the current world state and maintain narrative continuity.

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

_SCOPE_GUIDANCE = {
    "location": (
        "This is a localized event affecting a single location. "
        "Choose a specific natural location and describe local-scale effects."
    ),
    "region": (
        "This is a regional event affecting multiple nearby locations. "
        "Choose a region or cluster of locations and describe widespread effects."
    ),
    "world": (
        "This is a GLOBAL catastrophe affecting the entire planet. "
        "This is extremely rare and should be truly cataclysmic — world-altering in scope. "
        "Think mass extinction, continental upheaval, divine intervention, or cosmic event."
    ),
}

_EXTRACTION_PROMPT = """The following text is an AI agent's response. Extract the structured JSON data from it.

Return ONLY the JSON object, nothing else. If the response contains JSON inside markdown code fences, extract it.

Agent response:
{response}
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 5B).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"])
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def _extract_json(
    state: LoreLiteState,
    raw_response: str,
    system_prompt: str,
    user_prompt: str,
) -> dict:
    """Extract structured JSON with up to 3 retries (re-invoking agent on failure).

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1) — retry wrapper semantics.
    """
    extraction_llm = build_llm(state["config"], temperature=0.0)
    backoff_base = state["config"]["backoff_base_seconds"]
    current_raw = raw_response
    last_exc: Exception | None = None

    for attempt in range(3):
        if attempt > 0:
            agent = _build_agent(state)
            agent_result = await agent.ainvoke(
                {
                    "messages": [
                        SystemMessage(content=system_prompt),
                        HumanMessage(content=user_prompt),
                    ]
                }
            )
            messages = agent_result.get("messages", [])
            if not messages:
                raise RuntimeError("Chance event agent returned no messages on retry")
            current_raw = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACTION_PROMPT.format(response=current_raw))]
            )
            extracted_text = extraction_result.content
            return parse_json_robust(extracted_text)
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Chance event JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)

    raise RuntimeError(
        "Chance event failed to produce valid JSON after 3 attempts"
    ) from last_exc


def _format_disaster_prompt(scope: str, event_type: str) -> str:
    """Return the disaster system prompt for the given scope and event type."""
    event_type_value = "natural" if event_type == "natural" else "unnatural"
    return _DISASTER_PROMPT_TEMPLATE.format(
        event_type=event_type,
        scope=scope,
        scope_guidance=_SCOPE_GUIDANCE[scope],
        event_type_value=event_type_value,
    )


def _build_user_prompt(state: LoreLiteState) -> str:
    """Assemble the shared user prompt for all chance disaster sub-agents."""
    recent_blocks = (
        state.get("completed_blocks", [])[-3:]
        if state.get("completed_blocks")
        else []
    )
    notable_events = state.get("step_notable_events", "")
    notable_block = (
        f"step_notable_events (previous step):\n{notable_events}\n\n"
        if notable_events else ""
    )
    return (
        f"current_year: {state['current_year']}\n"
        f"step_size: {state['config']['step_size']}\n"
        f"active_characters: {json.dumps(state.get('active_characters', []))}\n"
        f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
        f"location_files: {json.dumps(state.get('location_files', []))}\n"
        f"recent_completed_blocks: {json.dumps(recent_blocks)}\n\n"
        f"{notable_block}"
        "Use speclite_get to read relevant world documents before generating the result."
    )


# ---------------------------------------------------------------------------
# Main node
# ---------------------------------------------------------------------------

async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.0 — Chance Events.

    Ticks all accumulators:
    - Disasters (natural / supernatural): invokes LLM sub-agents, returns events.
    - Character creation: increments _pressure_spawn_character signal.
    - Character death (natural/unnatural): increments corresponding kill-pressure signal.

    No filesystem writes occur here; all character I/O is deferred to step_integration.

    Returns a dict of state mutations:
        - chance_accumulators: dict[str, float] (updated)
        - _chance_new_events: list[dict] (disaster events)
        - _pressure_spawn_character: int
        - _pressure_kill_natural: int
        - _pressure_kill_unnatural: int

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4).
    Implements (!SpecLite, docs/specs/PIPELINE.md, 3.7).
    """
    accumulators = state["chance_accumulators"]
    multipliers = state["config"]["chance_multipliers"]

    # Preserve pre-tick death accumulators so we can carry them across on skip
    death_categories = {"character_death_natural", "character_death_unnatural"}
    pre_tick_death = {cat: accumulators.get(cat, 0.0) for cat in death_categories}

    updated_accumulators, fired_categories = tick_accumulators(
        accumulators, multipliers
    )

    if not fired_categories:
        return {"chance_accumulators": updated_accumulators}

    new_events: list[dict] = []

    # Carry forward any existing pressure counts from this step (in case this
    # node were ever re-entered, though the graph doesn't do that).
    pressure_spawn = state.get("_pressure_spawn_character", 0)
    pressure_kill_natural = state.get("_pressure_kill_natural", 0)
    pressure_kill_unnatural = state.get("_pressure_kill_unnatural", 0)

    user_prompt = _build_user_prompt(state)

    for category in fired_categories:
        # ------------------------------------------------------------------
        # Character creation → pressure signal only (no LLM agent)
        # ------------------------------------------------------------------
        if category == "notable_character_creation":
            pressure_spawn += 1
            logger.info(
                "Phase 3.0: notable_character_creation fired (year %d) → "
                "_pressure_spawn_character now %d",
                state["current_year"],
                pressure_spawn,
            )
            continue

        # ------------------------------------------------------------------
        # Character death → pressure signal only (no LLM agent)
        # ------------------------------------------------------------------
        if category == "character_death_natural":
            pressure_kill_natural += 1
            logger.info(
                "Phase 3.0: character_death_natural fired (year %d) → "
                "_pressure_kill_natural now %d",
                state["current_year"],
                pressure_kill_natural,
            )
            continue

        if category == "character_death_unnatural":
            pressure_kill_unnatural += 1
            logger.info(
                "Phase 3.0: character_death_unnatural fired (year %d) → "
                "_pressure_kill_unnatural now %d",
                state["current_year"],
                pressure_kill_unnatural,
            )
            continue

        # ------------------------------------------------------------------
        # Natural disaster
        # ------------------------------------------------------------------
        if category.startswith("natural_disaster_"):
            scope = category.split("_", 2)[2]
            system_prompt = _format_disaster_prompt(scope, "natural")
        # ------------------------------------------------------------------
        # Supernatural disaster
        # ------------------------------------------------------------------
        elif category.startswith("supernatural_disaster_"):
            scope = category.split("_", 2)[2]
            system_prompt = _format_disaster_prompt(scope, "supernatural")
        else:
            logger.warning("Unknown chance category: %s", category)
            continue

        logger.info(
            "Phase 3.0: invoking %s agent (year %d)",
            category,
            state["current_year"],
        )

        agent = _build_agent(state)
        agent_result = await agent.ainvoke(
            {
                "messages": [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_prompt),
                ]
            }
        )

        messages = agent_result.get("messages", [])
        if not messages:
            logger.warning("Disaster agent for %s returned no messages", category)
            continue
        raw_response = messages[-1].content

        try:
            data = await _extract_json(state, raw_response, system_prompt, user_prompt)
        except RuntimeError as exc:
            logger.error("Failed to extract JSON for %s: %s", category, exc)
            continue

        new_events.append(data)
        logger.info(
            "Chance event: generated %s disaster at %s scale in %s",
            data.get("event_type"),
            data.get("scope"),
            data.get("location"),
        )

    return {
        "chance_accumulators": updated_accumulators,
        "_chance_new_events": new_events,
        "_pressure_spawn_character": pressure_spawn,
        "_pressure_kill_natural": pressure_kill_natural,
        "_pressure_kill_unnatural": pressure_kill_unnatural,
    }
