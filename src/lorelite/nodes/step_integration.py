"""Phase 3.3f pipeline node — Step Integration.

The per-step integration agent.  Runs after every event_integration fan-in
using the more capable ``integration_model``.

## Narrative mission
The three fan-out event generators produce *disjoint* timelines in parallel:

- **character events** — what characters planned and attempted this step.
- **natural events** — geological, meteorological, and ecological interruptions.
- **unnatural events** — magical, divine, or anomalous interruptions.

These three timelines are deliberately independent; they may contradict each
other.  The integration agent's job is to read all three, find where reality
interrupted plans, and weave a coherent narrative where characters *react* to
the world.  Characters try to recover their goals, adapt, or fully abandon and
pivot their plans.  This produces an organic "planned vs. reality" narrative
without any explicit coordination during fan-out.

## Responsibilities
1. Read all raw fan-out events and species narratives.
2. Synthesise an integrated events list that replaces the raw events in the
   StepTimeline.
3. Accept, reject, or modify organic birth/death proposals from character_lifecycle.
4. Honour chance pressure signals:
   - ``_pressure_spawn_character`` → create that many (or more) new notable characters.
   - ``_pressure_kill_natural`` / ``_pressure_kill_unnatural`` → kill appropriate
     characters; if no death fits narratively, the pressure signal carries forward.
5. Write all character file I/O for the step:
   - ERA sections for active characters.
   - New character files for approved births.
   - Death sections for approved deaths.
6. Assemble and append the final StepTimeline to ``step_timelines``.
7. Flush the completed step to ``docs/world/history/.steps/``.

This is the ONLY node permitted to write character files.

Implements (!SpecLite, docs/specs/AGENTS.md, 7.6) — Step Integration Agent.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5.4) — planned-vs-reality synthesis.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9) — integration staging fields.
"""

import json
import asyncio
import logging
import re
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_integration_llm, build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState, StepTimeline
from lorelite.tools.speclite import get_speclite_tools
from lorelite.tools.filesystem import (
    write_world_doc,
    append_to_world_doc,
    character_path,
    natural_location_path,
    species_path,
)
from lorelite.tools.citation_validator import validate_citations_warn
from lorelite.json_utils import parse_json_robust

logger = logging.getLogger(__name__)

_STEP_DIR = Path("docs/world/history/.steps")

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are the Step Integration Agent for LoreLite, a procedural world generation pipeline.

## Your Mission

Three independent narrative generators have just produced parallel, disjoint timelines for this time step:
- **character events** — what active characters planned to do and attempted.
- **natural events** — geological, meteorological, ecological, and astronomical reality.
- **unnatural events** — magical, divine, or anomalous interruptions.

These timelines are INDEPENDENT.  They may contradict each other.  Your job is to read all three and synthesise them into a single coherent integrated narrative where reality and intention collide.

## Narrative Mandate: Planned vs. Reality Interruption

Find every place where a natural or unnatural event intersects with — or outright shatters — what characters were attempting:

- A character was conquering a region, but a volcanic eruption destroyed their supply lines.
- Two species were negotiating a treaty, but a divine curse fell on one side's capital.
- A character was building a wonder, but a regional plague killed most of their workforce.

For each collision:
1. Show the CHARACTER REACTING — do they try to recover? Adapt their plan? Fully abandon and pivot?
2. Update the event description to reflect the reaction and its outcome.
3. Mark events as: "character_plan", "reality_interruption", or "reaction".

Where no collision exists, events may be included as-is.

## Character Pressure Signals

The user prompt will contain `pressure_spawn_character`, `pressure_kill_natural`, and `pressure_kill_unnatural` integers. These are signals from the chance accumulator system:

- **pressure_spawn_character > 0**: A new notable character MUST emerge this step. Create exactly this many (or more if narratively warranted) new characters. Use `speclite_get` to read species files and choose an appropriate species and birth location.
- **pressure_kill_natural > 0**: A character death by natural causes (old age, disease, plague) is strongly overdue. Review active characters and kill an appropriate one for each signal. If truly no character fits, the integration agent may skip a single signal, but pressure signals should not be ignored repeatedly.
- **pressure_kill_unnatural > 0**: Same, but for unnatural/violent causes (assassination, magical catastrophe, war casualty).

## Organic Proposals

`organic_births_pending` and `organic_deaths_pending` are proposals from the Character Lifecycle Agent. Review each:
- Accept a proposal if it fits the integrated narrative.
- Reject a proposal by omitting it from your output.
- You may also introduce additional births/deaths beyond the proposals if the narrative demands it.

## ERA Sections

`era_sections_pending` contains narrative ERA sections written by the Character Lifecycle Agent — one per active character. For each character:
- Use the ERA section as a basis, but REWRITE the actions and relationships to reflect the integrated narrative (especially any reality interruptions the character experienced).
- You may reference the same SpecLite citations the lifecycle agent used.
- Return the final ERA sections in `era_sections`.

## Output Format

Return a single JSON object with no markdown code fences:

```json
{
  "integrated_events": [
    {
      "year": <int>,
      "location": "<location name>",
      "event_type": "<natural|unnatural|character|character_plan|reality_interruption|reaction>",
      "character": "<primary character name, if applicable>",
      "description": "<2-5 sentence narrative>",
      "affected_species": ["<species>"],
      "affected_characters": ["<character>"]
    }
  ],
  "new_characters": [
    {
      "name": "<CamelCase_Name>",
      "species": "<species name>",
      "birth_year": <int>,
      "birth_location": "<natural location name>",
      "biography_sketch": "<2-3 sentence description>"
    }
  ],
  "died_characters": [
    {
      "name": "<character name>",
      "death_year": <int>,
      "cause": "<brief cause>",
      "final_summary": "<legacy and narrative significance, 2-3 sentences>"
    }
  ],
  "era_sections": {
    "<Character_Name>": {
      "actions": "<narrative of what they did this step, incorporating reality interruptions>",
      "relationships": "<interactions, alliances, betrayals>"
    }
  }
}
```

## World File Paths
When reading world documents with speclite_get, use EXACTLY these path patterns:
- Planet:                  docs/world/PLANET.md
- Natural locations:       docs/world/locations/natural/<NAME>.md
- Constructed locations:   docs/world/locations/constructed/<NAME>.md
- Regions:                 docs/world/locations/regions/<NAME>.md
- Species (ongoing):       docs/world/species/<NAME>.md
- Species (year-zero):     docs/world/species/INIT_<NAME>.md
- Characters:              docs/world/characters/<NAME>.md
- Timeline blocks:         docs/world/history/YEAR_XXXX_YYYY.md

Replace <NAME> with the exact file-safe name (spaces → underscores, no special characters).

## Pipeline Rules
- NEVER create test files, example files, sample files, or placeholder documents.
- Write only the documents the task explicitly requires.
- Do not create files whose names begin with "test_", "example_", "sample_", or "temp_".
"""

_EXTRACTION_PROMPT = """The following text is an AI agent's response. Extract the structured JSON data from it.

The response should contain a JSON object with keys:
- "integrated_events": list of event objects
- "new_characters": list of new character objects (may be empty)
- "died_characters": list of death objects (may be empty)
- "era_sections": dict mapping character names to objects with "actions" and "relationships"

If the response already contains valid JSON, return it cleaned. If it contains JSON inside
markdown code fences, extract it. Use empty lists/dicts as defaults for missing fields.

Return ONLY the JSON object, nothing else.

Agent response:
{response}
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent using integration_model (more capable).

    Implements (!SpecLite, docs/specs/CONFIG.md, 5.6).
    """
    llm = build_integration_llm(
        state["config"], temperature=state["config"]["temperature"]
    )
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


def _build_user_prompt(state: LoreLiteState, raw_timeline: dict) -> str:
    """Assemble the user prompt for the integration agent."""
    raw_events = raw_timeline.get("events", [])

    # Separate events by provenance tag (set by event_integration)
    chance_disasters = [e for e in raw_events if e.get("_source") == "chance_disaster"]
    natural_events   = [e for e in raw_events if e.get("_source") == "natural"]
    unnatural_events = [e for e in raw_events if e.get("_source") == "unnatural"]
    character_events = [e for e in raw_events if e.get("_source") == "character"]

    # Scrub internal _source tags before sending to the model
    def _strip_source(events: list[dict]) -> list[dict]:
        return [{k: v for k, v in e.items() if k != "_source"} for e in events]

    era_pending = state.get("_step_era_data", {})
    births_pending = state.get("_step_organic_births_pending", [])
    deaths_pending = state.get("_step_organic_deaths_pending", [])
    pressure_spawn = state.get("_pressure_spawn_character", 0)
    pressure_kill_nat = state.get("_pressure_kill_natural", 0)
    pressure_kill_unnat = state.get("_pressure_kill_unnatural", 0)

    recent_blocks = (state.get("completed_blocks", [])[-3:]
                     if state.get("completed_blocks") else [])
    notable_events = state.get("step_notable_events", "")
    notable_block = (
        f"step_notable_events (current step context):\n{notable_events}\n\n"
        if notable_events else ""
    )

    return (
        f"current_year: {state['current_year'] - state['config']['step_size']}\n"
        f"step_size: {state['config']['step_size']}\n"
        f"active_characters: {json.dumps(state.get('active_characters', []))}\n"
        f"species: {json.dumps(list(state.get('species_files', {}).keys()))}\n"
        f"recent_completed_blocks: {json.dumps(recent_blocks)}\n\n"
        f"pressure_spawn_character: {pressure_spawn}\n"
        f"pressure_kill_natural: {pressure_kill_nat}\n"
        f"pressure_kill_unnatural: {pressure_kill_unnat}\n\n"
        f"confirmed_disaster_events:\n{json.dumps(_strip_source(chance_disasters), indent=2)}\n\n"
        f"natural_events (reality — what the world did):\n{json.dumps(_strip_source(natural_events), indent=2)}\n\n"
        f"unnatural_events (reality — what forces beyond nature did):\n{json.dumps(_strip_source(unnatural_events), indent=2)}\n\n"
        f"character_events (plans — what characters attempted):\n{json.dumps(_strip_source(character_events), indent=2)}\n\n"
        f"species_narratives (species-level context):\n{json.dumps(raw_timeline.get('species_narratives', {}), indent=2)}\n\n"
        f"organic_births_pending (proposals from lifecycle agent — accept or reject):\n"
        f"{json.dumps(births_pending, indent=2)}\n\n"
        f"organic_deaths_pending (proposals from lifecycle agent — accept or reject):\n"
        f"{json.dumps(deaths_pending, indent=2)}\n\n"
        f"era_sections_pending (lifecycle agent ERA drafts — rewrite to reflect integrated narrative):\n"
        f"{json.dumps(era_pending, indent=2)}\n\n"
        f"{notable_block}"
        "Use speclite_get to read species files, character files, and any relevant location "
        "files before producing your integrated output."
    )


def _next_section_number(file_path: str) -> int:
    """Scan a markdown file for top-level section numbers and return the next.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8.1).
    """
    with open(file_path, "r", encoding="utf-8") as fh:
        content = fh.read()
    max_num = 1
    for line in content.splitlines():
        match = re.match(r"^#\s+(\d+)\.", line)
        if match:
            num = int(match.group(1))
            max_num = max(max_num, num)
    return max_num + 1


def _flush_step(step_timeline: StepTimeline, stop_year: int) -> None:
    """Write *step_timeline* to docs/world/history/.steps/ as JSON.

    The file naming convention mirrors that of event_integration (pre-refactor)
    for crash recovery and prior_step_file lookup compatibility.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2) — failure propagation.
    """
    width = 6 if stop_year >= 10_000 else 4
    year_str = str(step_timeline["year_start"]).zfill(width)
    _STEP_DIR.mkdir(parents=True, exist_ok=True)
    step_path = _STEP_DIR / f"step_{year_str}.json"
    try:
        step_path.write_text(json.dumps(step_timeline, indent=2), encoding="utf-8")
        logger.debug("Phase 3.3f: flushed step %s to %s", year_str, step_path)
    except Exception as exc:
        logger.warning(
            "Phase 3.3f: failed to flush step %s to disk: %s", year_str, exc
        )


def _write_character_files(
    state: LoreLiteState,
    integration_data: dict,
    character_files: dict[str, str],
    active_characters: list[str],
) -> tuple[list[dict], list[dict]]:
    """Write ERA sections, new character files, and death records to disk.

    Returns (character_additions, character_deaths) lists for the StepTimeline.
    """
    # Current year is already advanced by event_integration; step started at:
    step_start = state["current_year"] - state["config"]["step_size"]
    step_end = state["current_year"]

    new_char_records: list[dict] = []
    death_records: list[dict] = []

    # ---- New characters ----
    for birth in integration_data.get("new_characters", []):
        name = birth.get("name", "").strip()
        species = birth.get("species", "").strip()
        birth_year = birth.get("birth_year", step_start)
        birth_location = birth.get("birth_location", "").strip()
        sketch = birth.get("biography_sketch", "")

        if not name or not species:
            logger.warning("Step integration: skipping birth with missing name or species")
            continue

        sp_rel_path = species_path(species)
        loc_rel_path = natural_location_path(birth_location) if birth_location else ""
        loc_citation = f"(!SpecLite, {loc_rel_path})" if loc_rel_path else ""

        char_content = f"""# 1. Overview
{name}, a {species}. Status: alive. {sketch[:300]}

# 2. Biography
## 2.1. Birth
Born in {birth_year} at {birth_location}. {sketch}
(!SpecLite, {sp_rel_path})
{loc_citation}

## 2.2. Background
{sketch}
"""
        char_rel_path = character_path(name)
        abs_path = write_world_doc(char_rel_path, char_content)
        validate_citations_warn(char_content, virtual_path=f"{name}.md")
        character_files[name] = abs_path
        if name not in active_characters:
            active_characters.append(name)

        new_char_records.append(birth)
        logger.info("Phase 3.3f: created character '%s' at %s", name, abs_path)

    # ---- ERA sections ----
    era_sections: dict[str, dict] = integration_data.get("era_sections", {})
    for char_name, sections in era_sections.items():
        if char_name not in character_files:
            logger.warning(
                "Phase 3.3f: ERA section for '%s' but no character_files entry; skipping",
                char_name,
            )
            continue

        char_abs_path = character_files[char_name]
        section_num = _next_section_number(char_abs_path)
        actions = sections.get("actions", "")
        relationships = sections.get("relationships", "")

        # Build citation for this character's species if available
        species_key = state.get("_step_era_data", {}).get(char_name, {}).get("species", "")
        sp_citation = (
            f"(!SpecLite, {species_path(species_key)})" if species_key and species_key != "Unknown" else ""
        )

        era_section = f"""# {section_num}. Era: Year {step_start}-{step_end}
## {section_num}.1. Actions
{actions}
{sp_citation}

## {section_num}.2. Relationships
{relationships}
"""
        char_rel_path = character_path(char_name)
        append_to_world_doc(char_rel_path, era_section)
        logger.info("Phase 3.3f: appended ERA section for character '%s'", char_name)

    # ---- Deaths (AFTER ERA sections so death record comes last) ----
    for death in integration_data.get("died_characters", []):
        name = death.get("name", "").strip()
        death_year = death.get("death_year", step_start)
        cause = death.get("cause", "Unknown")
        summary = death.get("final_summary", "")

        if not name:
            logger.warning("Phase 3.3f: skipping death with missing name")
            continue
        if name not in character_files:
            logger.warning(
                "Phase 3.3f: death for '%s' but no character_files entry; skipping", name
            )
            continue

        char_abs_path = character_files[name]
        death_section_num = _next_section_number(char_abs_path)
        death_section = f"""# {death_section_num}. Death
Died in {death_year}. Cause: {cause}.

{summary}
"""
        char_rel_path = character_path(name)
        append_to_world_doc(char_rel_path, death_section)
        if name in active_characters:
            active_characters.remove(name)

        death_records.append(death)
        logger.info("Phase 3.3f: character '%s' died", name)

    return new_char_records, death_records


# ---------------------------------------------------------------------------
# Main node
# ---------------------------------------------------------------------------

async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.3f — Step Integration.

    Synthesises the per-step narrative, writes all character files, completes
    the StepTimeline, appends it to ``step_timelines``, and flushes it to disk.

    Returns a dict of state mutations:
        - step_timelines: list[StepTimeline] (updated)
        - character_files: dict[str, str] (updated)
        - active_characters: list[str] (updated)
        - _step_character_additions: list[dict]
        - _step_character_deaths: list[dict]

    Implements (!SpecLite, docs/specs/AGENTS.md, 7.6).
    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5.4).
    """
    raw_timeline: dict = state.get("_current_step_raw_timeline", {})
    year_start = raw_timeline.get("year_start", state["current_year"] - state["config"]["step_size"])
    year_end = raw_timeline.get("year_end", state["current_year"])

    logger.info(
        "Phase 3.3f: starting step integration for years %d–%d",
        year_start,
        year_end,
    )

    agent = _build_agent(state)
    user_prompt = _build_user_prompt(state, raw_timeline)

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
        raise RuntimeError("Step Integration Agent returned no messages")
    raw_response = messages[-1].content

    # Extract JSON with retry
    extraction_llm = build_llm(state["config"], temperature=0.0)
    backoff_base = state["config"]["backoff_base_seconds"]
    integration_data: dict = {}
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
                raise RuntimeError("Phase 3.3f agent returned no messages on retry")
            raw_response = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACTION_PROMPT.format(response=raw_response))]
            )
            integration_data = parse_json_robust(extraction_result.content)
            break
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Phase 3.3f JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            "Phase 3.3f failed to produce valid JSON after 3 attempts"
        ) from last_exc

    # --- Write all character files ---
    character_files = dict(state.get("character_files", {}))
    active_characters = list(state.get("active_characters", []))

    char_additions, char_deaths = _write_character_files(
        state, integration_data, character_files, active_characters
    )

    # --- Assemble final StepTimeline ---
    integrated_events = integration_data.get("integrated_events", [])
    if not integrated_events:
        # Fallback: keep raw events if integration produced nothing
        logger.warning(
            "Phase 3.3f: integrated_events empty — falling back to raw fan-out events"
        )
        integrated_events = [
            {k: v for k, v in e.items() if k != "_source"}
            for e in raw_timeline.get("events", [])
        ]

    final_timeline: StepTimeline = {
        "year_start": year_start,
        "year_end": year_end,
        "character_additions": char_additions,
        "character_deaths": char_deaths,
        "species_narratives": raw_timeline.get("species_narratives", {}),
        "population_snapshots": raw_timeline.get("population_snapshots", {}),
        "events": integrated_events,
    }

    updated_step_timelines = list(state.get("step_timelines", []))
    updated_step_timelines.append(final_timeline)

    # Flush completed step to disk for crash recovery and prior_step_file lookup
    _flush_step(final_timeline, state["config"].get("stop_year", 9_999))

    logger.info(
        "Phase 3.3f complete: integrated step %d–%d "
        "(%d integrated events, %d new characters, %d deaths, %d ERA sections written)",
        year_start,
        year_end,
        len(integrated_events),
        len(char_additions),
        len(char_deaths),
        len(integration_data.get("era_sections", {})),
    )

    return {
        "step_timelines": updated_step_timelines,
        "character_files": character_files,
        "active_characters": active_characters,
        "_step_character_additions": char_additions,
        "_step_character_deaths": char_deaths,
    }
