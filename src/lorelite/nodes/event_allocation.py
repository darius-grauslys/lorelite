"""Phase 3.3a pipeline node — Event Allocation.

Determines how many organic events of each type to generate this step by
sampling uniformly from the configured [min, max] ranges.  No LLM is
invoked; this is a pure-Python routing node that feeds the three parallel
event-generation branches (natural_events_gen, unnatural_events_gen,
character_events_gen).

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) — events timeline.
Implements (!SpecLite, docs/specs/CONFIG.md, 9) — step event limits.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6) — event fan-out scratch fields.
"""

import logging
import random

from lorelite.state import LoreLiteState

logger = logging.getLogger(__name__)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node: sample event counts for this step and store as scratch fields.

    Returns a dict of state mutations:
        - _alloc_natural_count: int
        - _alloc_unnatural_count: int
        - _alloc_character_count: int

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 5).
    """
    limits = state["config"]["step_event_limits"]

    n_natural = random.randint(limits["natural_min"], limits["natural_max"])
    n_unnatural = random.randint(limits["supernatural_min"], limits["supernatural_max"])
    n_character = random.randint(limits["character_min"], limits["character_max"])

    logger.info(
        "Phase 3.3a: event allocation — natural=%d, unnatural=%d, character=%d "
        "(year %d)",
        n_natural, n_unnatural, n_character, state["current_year"],
    )

    return {
        "_alloc_natural_count": n_natural,
        "_alloc_unnatural_count": n_unnatural,
        "_alloc_character_count": n_character,
    }
