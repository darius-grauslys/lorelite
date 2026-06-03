# 1. Overview

Phase 2 of the LoreLite pipeline. The Narrative Seed Agent defines the mortal races and the canonical year zero — the moment recorded history begins. This phase reads the world created in Phase 1 and establishes the initial populations, cultures, and territories that the history loop will evolve.

# 2. Year Zero Canon

## 2.1. Mortal Race Origins

Year zero is the canonical start of recorded history in this world. It does not necessarily mean the species are newly created — they may have existed for millennia in a pre-history period. Year zero marks the point at which the LoreLite pipeline begins tracking events in detail.

The Narrative Seed Agent must justify each species' existence within the world's cosmology as established in `PLANET.md` (see (!SpecLite, docs/specs/WORLD_GEN.md, 2.1) for cosmology types):

- In a **scientific** world, species evolved from the planet's biosphere. Their traits are products of natural selection and environment.
- In a **magical** world, species may have been shaped by ambient magic, mutated by ley line exposure, or descended from magical creatures.
- In a **divine** world, species may have been created by deities, crafted for specific purposes, or emerged from divine conflicts.
- In **other** cosmologies, origins follow whatever rules the world establishes.

The agent reads the planet and location files via `speclite_get` to ensure species origins are geographically and cosmologically grounded.

## 2.2. Initial Population Rules

Each species begins with a population appropriate to its biology, territory, and the world's carrying capacity. The agent must specify:

- **Starting population**: A concrete number (e.g., 50,000 Elves, 200,000 Humans).
- **Population distribution**: Which locations each species occupies, with approximate numbers per location.
- **Growth capacity**: Whether the species is expanding, stable, or declining at year zero.
- **Inter-species awareness**: Which species know of each other's existence at year zero, based on geographic proximity.

# 3. Species Initialization

## 3.1. INIT File Generation

For each species, the agent produces an `INIT_<SPECIES>.md` file following the format in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.1). This is the year-zero snapshot and is immutable after creation — it serves as the canonical reference for how each species began.

Each INIT file contains:
- Species name and any alternate names.
- Physical description and distinguishing traits.
- Origin story consistent with the world's cosmology.
- Starting population and territorial distribution (citing location files).
- Cultural overview: social structure, technology level, belief systems, language.
- Relationship to other species (if aware of them).
- A citation to `PLANET.md` for cosmological justification.

## 3.2. Species File Creation

Alongside each INIT file, the agent creates an ongoing `<SPECIES>.md` file following the format in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.2). This file is initialized with year-zero data and will be updated by the history loop as events unfold. The species file cites the INIT file as its founding document.

The initial species file contains:
- Overview of the species (updated over time).
- A "Year 0" era section with population snapshot and territorial summary.
- Citations to the INIT file and relevant location files.

# 4. Agent Behavior

## 4.1. Input

The Narrative Seed Agent receives:
- Access to `PLANET.md` via `speclite_get` (planet formation, cosmology, geography).
- Access to all natural location files via `speclite_get` (terrain, resources, habitability).
- The `cosmology_prompt` from config for additional flavor guidance.

The agent should use `speclite_get` to read each location's habitability assessment when deciding species placement.

## 4.2. Output

The agent produces structured output that the pipeline node parses into:
- `N` INIT files at `docs/world/species/INIT_<SPECIES>.md`.
- `N` species files at `docs/world/species/<SPECIES>.md`.

The number of species is determined by the agent based on what the world can support. A typical range is 3-8 species, but the agent may produce more or fewer based on the world's complexity.

All output must be SpecLite-compliant per (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8).

## 4.3. State Mutations

After Phase 2, the pipeline state is updated:
- `species_files` ← map of species name to file path for each created species.
- `current_year` ← `0` (confirmed; history loop begins at year 0).
- `active_characters` ← `[]` (no characters exist yet; they emerge in Phase 3.1).
- `step_index` ← `0`.
- `block_index` ← `0`.
