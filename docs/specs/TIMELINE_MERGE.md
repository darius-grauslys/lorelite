# 1. Overview

Phase 4 of the LoreLite pipeline. After `step_count` history loop iterations accumulate, this phase merges the disjoint step timelines into a single coherent narrative block, reviews it for consistency, consolidates review feedback, and analyzes it for constructed locations. The output is a finalized timeline file and any new constructed location documents.

# 2. Merge Process

## 2.1. Disjoint Timeline Collection

The merge begins with `step_count` `StepTimeline` entries in the state accumulator (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 7.1)). Each entry contains character lifecycle changes, species narratives, population snapshots, and events for one `step_size` interval. With defaults, this is 10 entries covering 100 years.

The Timeline Merger Agent (see (!SpecLite, docs/specs/AGENTS.md, 8)) receives all entries and produces a unified markdown document.

## 2.2. Merge Strategy

The merger follows these principles:

- **Chronological ordering**: Events, character actions, and species developments are arranged in time order within each interval.
- **Interval preservation**: Each `step_size` interval retains its own subsection in the output. The 10-year granularity is preserved within the block.
- **Contradiction resolution**: Where sub-phase outputs conflict (e.g., species timeline describes peace while events timeline describes a flood devastating the same region), the merger reconciles them into a coherent narrative.
- **Cross-species interaction**: Where species timelines imply interactions (territorial overlap, trade routes, shared characters), the merger makes these explicit.
- **Citation propagation**: All citations from the original sub-phase outputs are preserved and propagated into the merged document.

# 3. Output Format

## 3.1. File Naming Convention

Merged timeline files are named `YEAR_XXXX_YYYY.md` where `XXXX` is the starting year (zero-padded to 4+ digits) and `YYYY` is the ending year (exclusive). With defaults (step_size=10, step_count=10), the first file is `YEAR_0000_0100.md`, the second is `YEAR_0100_0200.md`, etc.

Files are written to `docs/world/history/`. The full format is defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7).

## 3.2. Interval Structure

Each timeline file contains one subsection per time step interval. For a 100-year block with 10-year steps, there are 10 interval subsections. Each interval subsection is titled with the year range (e.g., "Year 0-9") and contains:

- A **Species** subsection with a child subsection per species.
- A **Characters** subsection with a child subsection per active character.
- An **Events** subsection listing natural and unnatural events.

The detailed structure is defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7.2).

## 3.3. Species Subsections

Within each interval's Species section, each species gets a subsection containing:

- Narrative summary of the species' activities during the interval.
- Population snapshot (start, end, delta).
- A citation targeting the species file at path `docs/world/species/<SPECIES>.md`.

## 3.4. Character Subsections

Within each interval's Characters section, each character active during that interval gets a subsection containing:

- What the character did during the interval.
- Any status changes (birth, major event, death).
- A citation targeting the character file at path `docs/world/characters/<NAME>.md`.

Characters who are born or die during the interval have their birth/death noted in the subsection with citations to both the character file and the relevant species file.

# 4. Post-Merger Poll

## 4.1. Species Review

The Post-Merger Review Agent (see (!SpecLite, docs/specs/AGENTS.md, 9)) reads the draft merge and evaluates species interactions. It checks for:

- **Missing consequences**: If species A's actions should affect species B (shared borders, trade, war), but species B's narrative doesn't reflect it.
- **Population inconsistencies**: If population deltas don't align with described events (e.g., a war is described but no population loss recorded).
- **Territorial conflicts**: If two species claim the same location without acknowledging each other.
- **Technology diffusion**: If a discovery by one species should logically spread to allied or neighboring species.

The agent outputs structured comments: `{species, issue, suggested_fix}`.

## 4.2. Character Review

The same agent evaluates character arcs within the merged timeline:

- **Orphaned characters**: Active characters who aren't mentioned in any interval.
- **Unresolved arcs**: Characters whose actions in prior blocks set up expectations that this block doesn't address.
- **Cross-species characters**: Characters who interact with species other than their own — these interactions should be reflected in both species' narratives.
- **Death consistency**: Characters who die should have their death reflected in their species' population numbers.

The agent outputs structured comments: `{character, issue, suggested_fix}`.

# 5. Final Consolidation

## 5.1. Consolidation Agent

The Final Consolidation Agent (see (!SpecLite, docs/specs/AGENTS.md, 10)) receives the draft merge and all review comments. It produces the final timeline block by:

- Integrating review comments as targeted edits to the draft (not a full rewrite).
- Ensuring all review-suggested citations are added.
- Verifying that the final document is internally consistent.
- Validating that all SpecLite citations reference existing files.

## 5.2. Back-Citation Injection

After producing the final timeline block, the consolidation agent produces a list of back-citation patches. These are appended to species and character files to create bidirectional links:

- **Species files**: Notable events from the timeline block are added as back-citations in the species file's running history. Only high-signal events qualify: wars, regime changes, territorial gains/losses, major discoveries, population crises. Citation target: path `docs/world/history/YEAR_XXXX_YYYY.md` with the interval section index.
- **Character files**: Significant character events from the timeline block are added as back-citations in the character file. Citation format follows the same pattern.

This creates the bidirectional citation graph: timeline → species/characters (forward refs) and species/characters → timeline (back refs). SpecLite's `speclite_see_impact` can then trace both directions.

## 5.3. File Write

The pipeline node (not the agent) performs the actual file writes:

1. Write the finalized timeline block to `docs/world/history/YEAR_XXXX_YYYY.md`.
2. Apply back-citation patches to the relevant species and character files.
3. Update pipeline state: append the file path to `completed_blocks`, clear `step_timelines`, `draft_merge`, and `review_comments`.

# 6. Location Construction Analysis

## 6.1. Construction Detection

After the timeline block is finalized and written, the Location Construction Agent (see (!SpecLite, docs/specs/AGENTS.md, 11)) analyzes the block to detect constructed locations. It reads the finalized timeline via `speclite_get` and looks for:

- **Explicit construction**: Narrative describing the founding of cities, building of fortifications, construction of temples, roads, ports, bridges, or other infrastructure.
- **Implicit construction**: Population growth in a location that implies urbanization. Territorial expansion that implies settlement construction. Trade references that imply market towns or ports.
- **Character-driven construction**: Characters who initiate building projects as part of their narrative arc.

Not every timeline block produces constructed locations. The agent may return an empty list.

## 6.2. Constructed Location Files

Each detected constructed location produces a new file at `docs/world/locations/constructed/<NAME>.md` following the format in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.2). Each file contains:

- An overview of the constructed location (≤512 characters).
- Type: city, fortress, temple, port, road, bridge, monument, etc.
- Builder: which species and/or character constructed it.
- Construction year: when building began (within the timeline block).
- Geographic parent: a citation to the natural location where it was built.
- Description: physical layout, purpose, significance.
- A citation targeting the timeline entry that describes the construction: path `docs/world/history/YEAR_XXXX_YYYY.md` with the construction section index.
- Citations to the builder species file and builder character file (if applicable).

## 6.3. Back-Citation Updates

After creating constructed location files, the pipeline also:

- Updates the builder species file with a citation to the new constructed location.
- Updates the builder character file (if applicable) with a citation to the new constructed location.
- Updates the natural location file (the geographic parent) with a citation to the new constructed location.

This ensures the constructed location is fully integrated into the citation graph from the moment of creation. Future history loop iterations will see it via `speclite_get` and may reference it in species territorial descriptions, character activities, or event locations.
