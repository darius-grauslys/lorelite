"""Phase 3.1b pipeline node — Character Timeline Integration.

Mechanically extracts SpecLite citations from the staged ERA section data
produced by character_lifecycle (Phase 3.1) and builds a cross-reference
summary for downstream nodes (species_timeline, event generators).

ERA sections are consumed from the ``_step_era_data`` state field (in-memory)
rather than from disk, because character_lifecycle no longer writes files —
all filesystem I/O is deferred to step_integration (Phase 3.3f).

This is a non-LLM node — purely regex-based extraction.

Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4) — character timeline integration.
Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8) — lifecycle staging fields.
"""

import logging
import os
import re

from lorelite.state import LoreLiteState

logger = logging.getLogger(__name__)


def _extract_citations_from_text(text: str) -> list[str]:
    """Extract all SpecLite citation paths from a markdown text string."""
    return re.findall(r"\(!SpecLite,\s*([^)]+)\)", text)


def _extract_name_from_citation_path(path: str) -> str | None:
    """Derive a display name from a ``docs/world/...`` file path.

    E.g. ``docs/world/characters/Some_Name.md`` → ``Some_Name``.
    Returns *None* if the path does not look like a file path.
    """
    path = path.strip()
    if "," in path:
        path = path.split(",")[0].strip()
    base = os.path.basename(path)
    if not base:
        return None
    name, _ = os.path.splitext(base)
    return name


def _sanitize_name(name: str) -> str:
    """Convert a display name to a file-safe filename fragment."""
    s = name.replace(" ", "_")
    s = re.sub(r"[^A-Za-z0-9_\-]", "", s)
    return s.strip("_")


def _build_notable_events_summary(
    current_year: int,
    step_size: int,
    chance_new_events: list[dict],
    organic_births_pending: list[dict],
    organic_deaths_pending: list[dict],
    pressure_spawn: int,
    pressure_kill_natural: int,
    pressure_kill_unnatural: int,
    cross_refs: dict[str, dict],
) -> str:
    """Build a markdown Notable Events summary with SpecLite back-citations.

    Collects disasters (from chance_events), organic birth/death proposals
    (from character_lifecycle), chance pressure signals, and character
    interaction cross-references confirmed so far in the current step.

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4).
    """
    year_end = current_year + step_size
    sections: list[str] = []

    # --- Chance pressure signals ---
    pressure_lines: list[str] = []
    if pressure_spawn > 0:
        pressure_lines.append(
            f"- Character creation pressure: {pressure_spawn} signal(s) fired this step. "
            "The integration agent will spawn notable character(s)."
        )
    if pressure_kill_natural > 0:
        pressure_lines.append(
            f"- Natural-death pressure: {pressure_kill_natural} signal(s) fired this step. "
            "The integration agent may kill a character by natural causes."
        )
    if pressure_kill_unnatural > 0:
        pressure_lines.append(
            f"- Unnatural-death pressure: {pressure_kill_unnatural} signal(s) fired this step. "
            "The integration agent may kill a character by unnatural causes."
        )
    if pressure_lines:
        sections.append("## Chance Pressures (pending integration)\n" + "\n".join(pressure_lines))

    # --- Proposed organic births (proposals from lifecycle agent) ---
    if organic_births_pending:
        lines = ["## Proposed Births (pending integration)"]
        for b in organic_births_pending:
            name = _sanitize_name(str(b.get("name", "Unknown")))
            species = b.get("species", "Unknown")
            birth_year = b.get("birth_year", current_year)
            location = _sanitize_name(str(b.get("birth_location", "")))
            lines.append(
                f"- **{name}** ({species}), proposed birth year {birth_year}"
                + (f" at {location}" if location else "")
            )
        sections.append("\n".join(lines))

    # --- Proposed organic deaths (proposals from lifecycle agent) ---
    if organic_deaths_pending:
        lines = ["## Proposed Deaths (pending integration)"]
        for d in organic_deaths_pending:
            name = _sanitize_name(str(d.get("name", "Unknown")))
            death_year = d.get("death_year", current_year)
            cause = str(d.get("cause", "Unknown"))[:120]
            lines.append(
                f"- **{name}**, proposed death year {death_year}. Cause: {cause}."
            )
        sections.append("\n".join(lines))

    # --- Disasters (chance-gated, already confirmed) ---
    if chance_new_events:
        lines = ["## Disasters (confirmed this step)"]
        for e in chance_new_events:
            year = e.get("year", current_year)
            location = _sanitize_name(str(e.get("location", "")))
            event_type = e.get("event_type", "natural")
            scope = e.get("scope", "")
            desc = str(e.get("description", ""))[:140]
            loc_citation = (
                f" (!SpecLite, docs/world/locations/natural/{location}.md)"
                if location else ""
            )
            scope_label = f", {scope}" if scope else ""
            lines.append(
                f"- Year {year}: [{event_type}{scope_label}] "
                + (f"{location} — " if location else "")
                + f"{desc}{loc_citation}"
            )
        sections.append("\n".join(lines))

    # --- Character Interactions (from ERA cross-references) ---
    interaction_lines: list[str] = []
    for char_name, refs in cross_refs.items():
        cited_chars = refs.get("characters_cited", [])
        if cited_chars:
            char_citation = f"(!SpecLite, docs/world/characters/{_sanitize_name(char_name)}.md)"
            other_citations = " ".join(
                f"(!SpecLite, docs/world/characters/{_sanitize_name(c)}.md)"
                for c in cited_chars
            )
            others_str = ", ".join(f"**{c}**" for c in cited_chars)
            interaction_lines.append(
                f"- **{char_name}** interacted with {others_str} this step. "
                f"{char_citation} {other_citations}"
            )
    if interaction_lines:
        sections.append("## Character Interactions\n" + "\n".join(interaction_lines))

    if not sections:
        return ""

    header = f"# Notable Events: Year {current_year}-{year_end}\n"
    return header + "\n\n".join(sections)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function for Phase 3.1b — Character Timeline Integration.

    Reads staged ERA data from ``_step_era_data`` (in-memory, not from disk),
    extracts SpecLite citations from actions/relationships text, and builds the
    ``step_notable_events`` summary for downstream nodes.

    Returns a dict of state mutations:
        - _character_cross_references: dict[str, dict]
        - step_notable_events: str

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4).
    """
    era_data: dict[str, dict] = state.get("_step_era_data", {})
    active_characters: list[str] = state.get("active_characters", [])

    cross_refs: dict[str, dict] = {}

    for char_name in active_characters:
        char_era = era_data.get(char_name)
        if char_era is None:
            logger.debug(
                "Phase 3.1b: no staged ERA data for active character '%s'; skipping",
                char_name,
            )
            continue

        # Concatenate actions + relationships text for citation extraction
        era_text = (
            char_era.get("actions", "") + "\n" + char_era.get("relationships", "")
        )
        raw_citations = _extract_citations_from_text(era_text)

        characters_cited: list[str] = []
        species_cited: list[str] = []
        locations_cited: list[str] = []
        other_cited: list[str] = []

        for citation in raw_citations:
            derived_name = _extract_name_from_citation_path(citation)
            if derived_name is None:
                derived_name = citation.strip()

            if "/characters/" in citation:
                characters_cited.append(derived_name)
            elif "/species/" in citation:
                species_cited.append(derived_name)
            elif "/locations/" in citation:
                locations_cited.append(derived_name)
            else:
                other_cited.append(derived_name)

        cross_refs[char_name] = {
            "characters_cited": characters_cited,
            "species_cited": species_cited,
            "locations_cited": locations_cited,
            "other_cited": other_cited,
            "era_text": era_text,
        }

        logger.info(
            "Phase 3.1b: extracted %d citation(s) from staged ERA data for '%s'",
            len(raw_citations),
            char_name,
        )

    notable_summary = _build_notable_events_summary(
        current_year=state.get("current_year", 0),
        step_size=state["config"]["step_size"],
        chance_new_events=state.get("_chance_new_events", []),
        organic_births_pending=state.get("_step_organic_births_pending", []),
        organic_deaths_pending=state.get("_step_organic_deaths_pending", []),
        pressure_spawn=state.get("_pressure_spawn_character", 0),
        pressure_kill_natural=state.get("_pressure_kill_natural", 0),
        pressure_kill_unnatural=state.get("_pressure_kill_unnatural", 0),
        cross_refs=cross_refs,
    )

    if notable_summary:
        logger.info(
            "Phase 3.1b: built Notable Events summary (%d chars) for year %d",
            len(notable_summary),
            state.get("current_year", 0),
        )

    return {
        "_character_cross_references": cross_refs,
        "step_notable_events": notable_summary,
    }
