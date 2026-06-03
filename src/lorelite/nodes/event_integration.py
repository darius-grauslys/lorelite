"""Phase 3.3e pipeline node — Event Integration (fan-in).

Collects results from the three parallel event-generation branches
(natural_events_gen, unnatural_events_gen, character_events_gen) and the
chance_events disaster events, assembles a *partial* StepTimeline (without
character data or the integrated events list), and stores it in
``_current_step_raw_timeline`` for the step_integration node.

``step_integration`` (Phase 3.3f) completes the timeline by:
  - synthesising the integrated events list from the raw fan-out events
  - adding character_additions and character_deaths
  - appending the finished StepTimeline to ``step_timelines``
  - flushing it to docs/world/history/.steps/

Loop control fields (``current_year``, ``step_index``) are advanced here so
that ``check_block_complete`` (evaluated after step_integration) reads the
correct values.

This node performs no LLM calls and no filesystem writes.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) — events timeline.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 7) — step output and accumulation.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.4) — loop control fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.5) — accumulator fields.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) — chance event integration.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6) — event fan-out scratch fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9) — integration staging fields.
"""

import logging

from lorelite.state import LoreLiteState

logger = logging.getLogger(__name__)


async def run(state: LoreLiteState) -> dict:
    """LangGraph fan-in node for Phase 3.3e — Event Integration.

    Merges raw organic events from the three parallel generator branches with
    probabilistic disaster events, then assembles a partial StepTimeline and
    stores it in ``_current_step_raw_timeline``.  Does NOT append to
    ``step_timelines`` — that is done by step_integration after synthesis.

    Returns a dict of state mutations:
        - _current_step_raw_timeline: dict (partial StepTimeline)
        - step_index: int (incremented)
        - current_year: int (advanced by step_size)

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 7).
    Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9).
    """
    # Collect organic events from all three parallel branches
    gen_natural: list[dict] = state.get("_gen_natural_events", [])
    gen_unnatural: list[dict] = state.get("_gen_unnatural_events", [])
    gen_character: list[dict] = state.get("_gen_character_events", [])

    # Collect probabilistic disaster events (character creation/death are now
    # handled as pressure signals, not events)
    chance_events_list: list[dict] = state.get("_chance_new_events", [])

    # Assemble raw events in source order so step_integration can identify
    # the provenance of each event (chance disasters first, then organic).
    raw_events = (
        [dict(e, _source="chance_disaster") for e in chance_events_list]
        + [dict(e, _source="natural") for e in gen_natural]
        + [dict(e, _source="unnatural") for e in gen_unnatural]
        + [dict(e, _source="character") for e in gen_character]
    )

    # Build the partial StepTimeline — character_additions, character_deaths,
    # and the final events list will be filled in by step_integration.
    partial_timeline: dict = {
        "year_start": state["current_year"],
        "year_end": state["current_year"] + state["config"]["step_size"],
        "character_additions": [],         # filled by step_integration
        "character_deaths": [],            # filled by step_integration
        "species_narratives": state.get("_step_species_narratives", {}),
        "population_snapshots": state.get("_step_population_snapshots", {}),
        "events": raw_events,              # replaced by integrated events in step_integration
    }

    new_current_year = state["current_year"] + state["config"]["step_size"]
    new_step_index = state["step_index"] + 1

    logger.info(
        "Phase 3.3e complete: assembled partial StepTimeline for years %d–%d "
        "(%d natural, %d unnatural, %d character, %d chance-disaster events; "
        "step_index now %d — awaiting step_integration)",
        partial_timeline["year_start"],
        partial_timeline["year_end"],
        len(gen_natural),
        len(gen_unnatural),
        len(gen_character),
        len(chance_events_list),
        new_step_index,
    )

    return {
        "_current_step_raw_timeline": partial_timeline,
        "step_index": new_step_index,
        "current_year": new_current_year,
    }
