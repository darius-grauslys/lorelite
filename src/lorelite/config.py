"""
LoreLite configuration loading and schema.

Implements (!SpecLite, docs/specs/CONFIG.md, 2) — configuration file loading.
Implements (!SpecLite, docs/specs/CONFIG.md, 7) — default values summary.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.1) — LoreLiteConfig TypedDict.
Implements (!SpecLite, docs/specs/CONFIG.md, 4.3) — num_regions.
Implements (!SpecLite, docs/specs/CONFIG.md, 8) — chance multiplier configuration.
Implements (!SpecLite, docs/specs/CONFIG.md, 5.5) — events_model.
Implements (!SpecLite, docs/specs/CONFIG.md, 5.6) — integration_model.
"""

import json
import os
from pathlib import Path
from typing import TypedDict

import yaml


class StepEventLimits(TypedDict):
    """Per-step event count limits for each organic event category.

    Probabilistic chance_events firings bypass these limits.
    Implements (!SpecLite, docs/specs/CONFIG.md, 9).
    """
    natural_min: int
    natural_max: int
    character_min: int
    character_max: int
    supernatural_min: int
    supernatural_max: int


class LoreLiteConfig(TypedDict):
    """Configuration values for the LoreLite pipeline.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 3.1).
    """
    stop_year: int
    step_size: int
    step_count: int
    max_locations: int
    num_regions: int
    cosmology_prompt: str
    model: str
    events_model: str
    integration_model: str
    base_url: str
    temperature: float
    max_tokens: int
    request_timeout: int
    max_retries: int
    backoff_base_seconds: int
    failure_behavior: str
    step_event_limits: StepEventLimits
    chance_multipliers: dict[str, float]


DEFAULTS: dict[str, object] = {
    "stop_year": 2000,
    "step_size": 10,
    "step_count": 10,
    "max_locations": 256,
    "num_regions": 6,
    "cosmology_prompt": "",
    "events_model": "",
    "integration_model": "",
    "base_url": "",
    "temperature": 0.7,
    "max_tokens": 16384,
    "request_timeout": 300,
    "max_retries": 3,
    "backoff_base_seconds": 8,
    "failure_behavior": "halt",
    "chance_multipliers": {
        "notable_character_creation": 1.01,
        "natural_disaster_location": 1.01,
        "natural_disaster_region": 1.005,
        "natural_disaster_world": 1.00000001,
        "supernatural_disaster_location": 1.008,
        "supernatural_disaster_region": 1.003,
        "supernatural_disaster_world": 1.00000001,
        "character_death_natural": 1.01,
        "character_death_unnatural": 1.005,
    },
    "step_event_limits": {
        "natural_min": 0,
        "natural_max": 10,
        "character_min": 10,
        "character_max": 50,
        "supernatural_min": 0,
        "supernatural_max": 10,
    },
}


def _merge_chance_multipliers(merged: dict) -> dict[str, float]:
    """Return a complete chance-multipliers dict with all keys cast to float."""
    raw = merged.get("chance_multipliers", {})
    result = dict(DEFAULTS["chance_multipliers"])
    result.update(raw)
    return {k: float(v) for k, v in result.items()}


def _parse_step_event_limits(merged: dict) -> StepEventLimits:
    """Return a fully-populated StepEventLimits from merged config, with defaults."""
    raw: dict = merged.get("step_event_limits", {})
    defaults: dict = DEFAULTS["step_event_limits"]  # type: ignore[assignment]
    return StepEventLimits(
        natural_min=int(raw.get("natural_min", defaults["natural_min"])),
        natural_max=int(raw.get("natural_max", defaults["natural_max"])),
        character_min=int(raw.get("character_min", defaults["character_min"])),
        character_max=int(raw.get("character_max", defaults["character_max"])),
        supernatural_min=int(raw.get("supernatural_min", defaults["supernatural_min"])),
        supernatural_max=int(raw.get("supernatural_max", defaults["supernatural_max"])),
    )


def load_config(path: str | None = None) -> LoreLiteConfig:
    """Load LoreLite configuration from YAML or JSON.

    If *path* is None, searches the current working directory for
    ``lorelite.yaml`` (preferred) or ``lorelite.json``.

    Missing keys are filled from the defaults defined in
    (!SpecLite, docs/specs/CONFIG.md, 7).
    """
    raw: dict[str, object] = {}

    if path is None:
        cwd = Path.cwd()
        yaml_path = cwd / "lorelite.yaml"
        json_path = cwd / "lorelite.json"
        if yaml_path.exists():
            path = str(yaml_path)
        elif json_path.exists():
            path = str(json_path)

    if path is not None and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            if path.lower().endswith(".yaml") or path.lower().endswith(".yml"):
                raw = yaml.safe_load(fh) or {}
            else:
                raw = json.load(fh)

    merged = dict(DEFAULTS)
    merged.update(raw)

    if "model" not in merged or not merged["model"]:
        raise ValueError(
            "Configuration key 'model' is required. "
            "Set it in lorelite.yaml or lorelite.json."
        )

    return LoreLiteConfig(
        stop_year=int(merged["stop_year"]),
        step_size=int(merged["step_size"]),
        step_count=int(merged["step_count"]),
        max_locations=int(merged["max_locations"]),
        num_regions=int(merged["num_regions"]),
        cosmology_prompt=str(merged.get("cosmology_prompt", "")),
        model=str(merged["model"]),
        events_model=str(merged.get("events_model", "")),
        integration_model=str(merged.get("integration_model", "")),
        base_url=str(merged.get("base_url", "")),
        temperature=float(merged["temperature"]),
        max_tokens=int(merged["max_tokens"]),
        request_timeout=int(merged["request_timeout"]),
        max_retries=int(merged["max_retries"]),
        backoff_base_seconds=int(merged["backoff_base_seconds"]),
        failure_behavior=str(merged["failure_behavior"]),
        step_event_limits=_parse_step_event_limits(merged),
        chance_multipliers=_merge_chance_multipliers(merged),
    )
