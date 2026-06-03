"""Phase 3.2 pipeline node — Species Timeline.

Constructs per-species narratives for the current time step, including
population tracking and cross-citations. Does not yet write to species
files (back-citation injection occurs during Phase 4.2).

Species narratives are generated from purely species-level context: species
files, PLANET.md, location files, and the step_notable_events summary.
Character files are NOT read here — the character-species relationship is
synthesised by the step_integration node (Phase 3.3f).

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 4) — species timeline.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 7.2) — StepTimeline species fields.
Implements (!SpecLite, docs/specs/AGENTS.md, 6) — Species Timeline Agent.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.2) — ongoing species format.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.3) — species citations.
"""

import asyncio
import json
import logging
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.json_utils import parse_json_robust
from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Species Timeline Agent for LoreLite, a procedural world generation pipeline.

Your task is to construct the narrative of what each species does during the current time step.

## Context Building
Use `speclite_get` to read:
- All species files (for population baselines and recent history).
- Location files (for territorial context).
- The most recent completed timeline block, if any (for continuity).
- The previous step's event record (`prior_step_file` if provided in the user prompt),
  to understand what actually occurred in the step immediately before this one.

Do NOT read individual character files. Character-species relationships are synthesised
by the integration agent (Phase 3.3f). You may reference characters by name if they are
mentioned in `step_notable_events`, but do not fetch their files.

## Narrative Requirements
For each species with nonzero population, generate a narrative markdown covering the current step interval. Address:
- Political developments: government changes, alliances, conflicts, treaties.
- Territorial changes: expansion, contraction, migration, colonization.
- Cultural events: religious movements, artistic achievements, philosophical shifts.
- Technological progress: inventions, discoveries, infrastructure.
- Inter-species interactions: trade, war, diplomacy, cultural exchange.
- Responses to any disasters or notable events listed in `step_notable_events`.

## Citation Requirements
- Each species narrative MUST cite the species file: `(!SpecLite, docs/world/species/<SPECIES>.md)`
- Territorial references MUST cite location files: `(!SpecLite, docs/world/locations/natural/<LOCATION>.md)`

## Population Tracking
For each species, output structured population data:
- start: population at the beginning of the interval.
- end: population at the end of the interval.
- delta: net change (end - start).
- causes: breakdown of change (births, deaths, migration, war, plague, famine, etc.).

Population numbers must be consistent with prior steps.

## Output Format
Return your result as a single JSON object with no markdown code fences around it:

{
  "species_narratives": {
    "Humans": "## Political Developments\\n...",
    "Elves": "## Political Developments\\n..."
  },
  "population_snapshots": {
    "Humans": {"start": 10000, "end": 10500, "delta": 500, "causes": "Natural growth offset by minor skirmishes..."},
    "Elves": {"start": 5000, "end": 4900, "delta": -100, "causes": "Declining birth rates..."}
  }
}

Species with zero population may be omitted from both objects.

## Notable Events (Current Step)
If `step_notable_events` is provided in the user prompt, read it carefully. It contains:
- Confirmed disasters that occurred this step (must be incorporated and not contradicted).
- Chance pressure signals indicating that a character creation or death may occur during
  this step (handled by the integration agent — you may acknowledge the pressure in
  species narrative if it fits, e.g. "unrest grows among the Elves..." without naming
  specific characters).
- Proposed organic births and deaths from the lifecycle agent (pending integration
  confirmation — treat as likely but not yet final).

## Prior Step Events
If `prior_step_file` is provided in the user prompt, use `speclite_get` to read it
before writing your narratives. It is a JSON record of every event from the step
immediately before this one — natural, unnatural, and character-driven — each entry
carrying a year, location, affected species, and affected characters.

Use it to ground your narratives in genuine continuity:
- Species affected by prior disasters are still recovering, migrating, or adapting.
- Locations that featured in prior events carry accumulated history and altered conditions.
- Characters who acted in the previous step have established recent deeds that shape
  how their species regards them now.

Do not write each step in isolation. The lower-level background of species life —
the migrations, the politics, the slow cultural shifts — should reflect and respond
to what the world record shows actually happened.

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
- "species_narratives": dict mapping species name to markdown narrative string
- "population_snapshots": dict mapping species name to object with "start", "end", "delta", "causes"

If the response already contains valid JSON, return it cleaned. If it contains JSON inside markdown code fences, extract it. If it is missing fields, infer them or use empty defaults.

Return ONLY the JSON object, nothing else.

Agent response:
{response}
"""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 6).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.2 — Species Timeline.

    Returns a dict of state mutations:
        - _step_species_narratives: dict[str, str]
        - _step_population_snapshots: dict[str, dict]

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 4).
    """
    agent = _build_agent(state)

    recent_blocks = (
        state.get("completed_blocks", [])[-3:]
        if state.get("completed_blocks")
        else []
    )

    notable_events = state.get("step_notable_events", "")
    notable_block = (
        f"step_notable_events (current step — MUST read):\n{notable_events}\n\n"
        if notable_events else ""
    )

    # Compute the citation path for the previous step's event record so the agent
    # can read it with speclite_get.  The width (4 or 6 digits) mirrors the
    # convention used when the step file was written by event_integration.
    prev_year = state["current_year"] - state["config"]["step_size"]
    prior_step_line = ""
    if prev_year >= 0:
        stop_year = state["config"].get("stop_year", 9_999)
        _width = 6 if stop_year >= 10_000 else 4
        _prior_path = (
            Path("docs/world/history/.steps")
            / f"step_{str(prev_year).zfill(_width)}.json"
        )
        if _prior_path.exists():
            prior_step_line = f"prior_step_file: {_prior_path}\n"

    user_prompt = (
        f"current_year: {state['current_year']}\n"
        f"step_size: {state['config']['step_size']}\n"
        f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
        f"recent_completed_blocks: {json.dumps(recent_blocks)}\n"
        f"{prior_step_line}"
        f"{notable_block}"
        "Use speclite_get to read species files, location files, and the most recent "
        "timeline block (if any) before writing narratives. Do NOT read individual "
        "character files — character-species integration occurs in a later step."
    )

    logger.info(
        "Phase 3.2: invoking Species Timeline Agent (year %d)",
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
        raise RuntimeError("Species Timeline Agent returned no messages")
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
                raise RuntimeError("Phase 3.2 agent returned no messages on retry")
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
                    "Phase 3.2 JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            "Phase 3.2 failed to produce valid JSON after 3 attempts"
        ) from last_exc

    species_narratives = data.get("species_narratives", {})
    population_snapshots = data.get("population_snapshots", {})

    return {
        "_step_species_narratives": species_narratives,
        "_step_population_snapshots": population_snapshots,
    }
