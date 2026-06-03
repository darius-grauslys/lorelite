"""
Chance accumulator engine for probabilistic world events.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) — chance accumulator mechanics.
Implements (!SpecLite, docs/specs/CONFIG.md, 8) — chance multiplier defaults.
"""

from __future__ import annotations

import logging
import random

logger = logging.getLogger(__name__)

THRESHOLD: float = 1.01

ACCUMULATOR_CATEGORIES: list[str] = [
    "notable_character_creation",
    "natural_disaster_location",
    "natural_disaster_region",
    "natural_disaster_world",
    "supernatural_disaster_location",
    "supernatural_disaster_region",
    "supernatural_disaster_world",
    "character_death_natural",
    "character_death_unnatural",
]

DEFAULT_MULTIPLIERS: dict[str, float] = {
    "notable_character_creation": 1.01,
    "natural_disaster_location": 1.01,
    "natural_disaster_region": 1.005,
    "natural_disaster_world": 1.00000001,
    "supernatural_disaster_location": 1.008,
    "supernatural_disaster_region": 1.003,
    "supernatural_disaster_world": 1.00000001,
    "character_death_natural": 1.01,
    "character_death_unnatural": 1.005,
}


def create_initial_accumulators(multipliers: dict[str, float]) -> dict[str, float]:
    """Return a fresh accumulator mapping each category to its multiplier."""
    return {category: multipliers[category] for category in ACCUMULATOR_CATEGORIES}


def tick_accumulators(
    accumulators: dict[str, float],
    multipliers: dict[str, float],
) -> tuple[dict[str, float], list[str]]:
    """Advance every accumulator by one tick.

    Returns the updated accumulators and a list of categories that fired.
    """
    updated = dict(accumulators)
    fired: list[str] = []

    for category in ACCUMULATOR_CATEGORIES:
        multiplier = multipliers[category]
        updated[category] *= multiplier

        if updated[category] >= THRESHOLD:
            chance = updated[category] - 1.0
            if random.random() < chance:
                logger.debug("Accumulator fired: %s", category)
                updated[category] = multiplier
                fired.append(category)
            else:
                updated[category] **= 2
                logger.debug(
                    "Accumulator failed roll: %s (squared to %.12f)",
                    category,
                    updated[category],
                )

    return updated, fired
