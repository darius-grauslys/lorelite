"""
LoreLite pipeline state schema.

Implements (!SpecLite, docs/specs/PIPELINE.md, 3.2) — LoreLiteState TypedDict.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.3) — world state fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.4) — loop control fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.5) — accumulator fields.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 7.1) — StepTimeline TypedDict.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.3) — region_files world state field.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) — chance accumulator state.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6) — event fan-out scratch fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.7) — chance pressure signal fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8) — lifecycle staging fields.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9) — integration staging fields.
"""

from typing import TypedDict

from lorelite.chance import create_initial_accumulators
from lorelite.config import LoreLiteConfig


class StepTimeline(TypedDict):
    """Disjoint timeline fragment produced by one history loop iteration.

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 7.1).
    """
    year_start: int
    year_end: int
    character_additions: list[dict]
    character_deaths: list[dict]
    species_narratives: dict[str, str]
    population_snapshots: dict[str, dict]
    events: list[dict]


class LoreLiteState(TypedDict):
    """Complete pipeline state carried through the LangGraph.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 3.2).
    """
    config: LoreLiteConfig

    planet_file: str
    location_files: list[str]
    region_files: list[str]
    species_files: dict[str, str]
    character_files: dict[str, str]
    constructed_location_files: list[str]

    current_year: int
    step_index: int
    block_index: int

    step_timelines: list[StepTimeline]
    draft_merge: str
    review_comments: str

    active_characters: list[str]
    completed_blocks: list[str]
    step_notable_events: str
    chance_accumulators: dict[str, float]

    # --- Event generation scratch fields (fan-out / fan-in) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6).
    _alloc_natural_count: int
    _alloc_unnatural_count: int
    _alloc_character_count: int
    _gen_natural_events: list[dict]
    _gen_unnatural_events: list[dict]
    _gen_character_events: list[dict]
    # Disaster events produced by chance_events LLM sub-agents.
    # Kept separate from organic fan-out events; passed into the partial timeline.
    _chance_new_events: list[dict]

    # --- Species timeline scratch fields (set by species_timeline) ---
    # Consumed by event_integration to populate the partial StepTimeline.
    _step_species_narratives: dict[str, str]
    _step_population_snapshots: dict[str, dict]

    # --- Character cross-references (set by character_timeline_integration) ---
    _character_cross_references: dict[str, dict]

    # --- Step output fields (set by step_integration) ---
    # Populated after integration; not consumed by any further node but preserved
    # in state for crash-recovery journaling and potential downstream inspection.
    _step_character_additions: list[dict]
    _step_character_deaths: list[dict]

    # --- Chance pressure signals (set by chance_events, consumed by step_integration) ---
    # These are integer counters incremented when a chance accumulator fires for the
    # corresponding category.  step_integration reads them as narrative pressure to
    # spawn new notable characters or kill existing ones.
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.7).
    _pressure_spawn_character: int
    _pressure_kill_natural: int
    _pressure_kill_unnatural: int

    # --- Lifecycle staging fields (set by character_lifecycle, consumed by step_integration) ---
    # ERA section data produced by the Character Lifecycle Agent.  Not yet written to
    # disk — step_integration performs all filesystem writes for the step.
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8).
    _step_era_data: dict[str, dict]
    _step_organic_births_pending: list[dict]
    _step_organic_deaths_pending: list[dict]

    # --- Integration staging field (set by event_integration, completed by step_integration) ---
    # Partial StepTimeline assembled by event_integration from the raw fan-out events.
    # character_additions, character_deaths, and the final integrated events list are
    # populated by step_integration before the timeline is appended to step_timelines.
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9).
    _current_step_raw_timeline: dict


def create_initial_state(config: LoreLiteConfig) -> LoreLiteState:
    """Return a fresh LoreLiteState with all fields initialized to defaults.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 4.2).
    """
    return LoreLiteState(
        config=config,
        planet_file="",
        location_files=[],
        region_files=[],
        species_files={},
        character_files={},
        constructed_location_files=[],
        current_year=0,
        step_index=0,
        block_index=0,
        step_timelines=[],
        draft_merge="",
        review_comments="",
        active_characters=[],
        completed_blocks=[],
        step_notable_events="",
        chance_accumulators=create_initial_accumulators(config["chance_multipliers"]),
        _alloc_natural_count=0,
        _alloc_unnatural_count=0,
        _alloc_character_count=0,
        _gen_natural_events=[],
        _gen_unnatural_events=[],
        _gen_character_events=[],
        _chance_new_events=[],
        _step_species_narratives={},
        _step_population_snapshots={},
        _character_cross_references={},
        _step_character_additions=[],
        _step_character_deaths=[],
        _pressure_spawn_character=0,
        _pressure_kill_natural=0,
        _pressure_kill_unnatural=0,
        _step_era_data={},
        _step_organic_births_pending=[],
        _step_organic_deaths_pending=[],
        _current_step_raw_timeline={},
    )
