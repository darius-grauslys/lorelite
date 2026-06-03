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
    _alloc_natural_count: int
    _alloc_unnatural_count: int
    _alloc_character_count: int
    _gen_natural_events: list[dict]
    _gen_unnatural_events: list[dict]
    _gen_character_events: list[dict]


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
    )
