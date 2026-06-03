# 1. Overview

Defines the directory layout, file naming conventions, and document format contracts for all generated world files under `./docs/world/`. Every file produced by the LoreLite pipeline must conform to SpecLite conventions and the schemas defined in this document.

# 2. Directory Layout

```
docs/world/
├── PLANET.md
├── locations/
│   ├── natural/
│   │   ├── <LOCATION_NAME>.md
│   │   └── ...
│   └── constructed/
│       ├── <LOCATION_NAME>.md
│       └── ...
├── species/
│   ├── INIT_<SPECIES>.md
│   ├── <SPECIES>.md
│   └── ...
├── characters/
│   ├── <CHARACTER_NAME>.md
│   └── ...
└── history/
    ├── YEAR_0000_0100.md
    ├── YEAR_0100_0200.md
    └── ...
```

- `PLANET.md` — Single file describing the world. Created in Phase 1 (see (!SpecLite, docs/specs/WORLD_GEN.md)).
- `locations/natural/` — Natural geographic features. Created in Phase 1. Up to `max_locations` files (see (!SpecLite, docs/specs/CONFIG.md, 4.1)).
- `locations/constructed/` — Built locations (cities, fortifications, etc.). Created in Phase 4.3 (see (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6)).
- `species/` — Species records. `INIT_*.md` files created in Phase 2 (see (!SpecLite, docs/specs/SEED_NARRATIVE.md)). Ongoing `*.md` files updated throughout Phase 3 and 4.
- `characters/` — Individual character files. Created and updated in Phase 3.1 (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 3)).
- `history/` — Merged timeline blocks. Created in Phase 4 (see (!SpecLite, docs/specs/TIMELINE_MERGE.md)).

# 3. PLANET.md Format

## 3.1. Required Sections

```
# 1. Overview             — ≤512 chars. World name and one-sentence description.
# 2. Cosmology            — How and why the world exists. Authoritative cosmology type.
# 3. Physical Properties  — Size, gravity, atmosphere, hydrosphere, celestial bodies.
# 4. Climate Systems      — Seasons, weather patterns, climate zones.
# 5. Geography            — Continents, oceans, major landforms.
# 6. World Phenomena      — Unique setting-specific features (magic tides, divine barriers, etc.).
```

Section 2 (Cosmology) is the authoritative record of the world's cosmology type. All downstream agents must respect it. The cosmology type must be explicitly stated: "Scientific", "Magical", "Divine", or a custom description.

## 3.2. Citation Rules

`PLANET.md` is a root document — it does not cite other world files (it is the first file created). It is cited BY:

- All natural location files (geographic context).
- All INIT species files (cosmological justification for species origins).
- Event timeline entries that reference world-level phenomena.

# 4. Location Files

## 4.1. Natural Location Schema

Files at `docs/world/locations/natural/<NAME>.md`. File names use the location name with spaces replaced by underscores (e.g., `Crimson_Desert.md`).

```
# 1. Overview              — ≤512 chars. Location type and key feature.
# 2. Geography             — Terrain, elevation, waterways, notable landmarks.
# 3. Climate               — Temperature range, precipitation, seasons.
# 4. Resources             — Available natural resources (water, minerals, soil, game, magical).
# 5. Habitability          — Assessment of sapient settlement potential.
```

**Required citations**:
- Section 2 must cite `PLANET.md` for geographic placement: target path `docs/world/PLANET.md`, section `5`.
- Section 2 must cite at least one region file: target path `docs/world/locations/regions/<NAME>.md`, section `2`.

**Receives citations from**:
- Species files referencing territorial presence.
- Timeline entries where events occur at this location.
- Constructed location files within this geographic area.

Natural location files may have a `# 6. Adjacency` section appended by the `location_adjacency` node, containing `(!SpecLite, docs/world/locations/natural/<NeighborName>.md)` citations.

## 4.2. Constructed Location Schema

Files at `docs/world/locations/constructed/<NAME>.md`. Created by the Location Construction Agent (see (!SpecLite, docs/specs/AGENTS.md, 11)) during Phase 4.3.

```
# 1. Overview              — ≤512 chars. Type, builder, and purpose.
# 2. Construction           — Builder species, builder character, construction year.
# 3. Geography             — Physical layout, position within the parent natural location.
# 4. Purpose               — Why it was built. Military, cultural, economic, religious.
# 5. Description           — Notable features, architecture, materials.
```

**Required citations**:
- Section 2 must cite the builder species: target path `docs/world/species/<SPECIES>.md`.
- Section 2 must cite the builder character (if applicable): target path `docs/world/characters/<NAME>.md`.
- Section 2 must cite the timeline entry describing construction: target path `docs/world/history/YEAR_XXXX_YYYY.md` with the construction section index.
- Section 3 must cite the parent natural location: target path `docs/world/locations/natural/<PARENT>.md`.

## 4.3. Region Schema

Files at `docs/world/locations/regions/<NAME>.md`. Region names use underscores for spaces.

```
# 1. Overview
[≤512 chars. Region name, dominant type (LAND_MASS or WATER_MASS), and key characteristic.]

# 2. Geography
[Physical description: extent, terrain/water character, notable features.]
[Must contain: (!SpecLite, docs/world/PLANET.md, 5)]

# 3. Template
[Must contain EXACTLY ONE of:]
[  (!SpecLite, docs/templates/regions/LAND_MASS.md)]
[  (!SpecLite, docs/templates/regions/WATER_MASS.md)]
[Citing zero or more than one template is a validation error.]

# 4. Climate
[Temperature range, precipitation, dominant weather.]

# 5. Location Quota
location_count: N
[N is a positive integer specifying how many natural locations belong to this region.]
[Must not exceed max_locations (see (!SpecLite, docs/specs/CONFIG.md, 4.1)).]

# 6. Adjacency
[Appended by the region_adjacency node after all regions are generated.]
[Contains (!SpecLite, docs/world/locations/regions/<NeighborName>.md) citations, one per line.]
[Empty at region creation time — do not write this section during region_gen.]
```

# 5. Species Files

## 5.1. INIT File Format

Files at `docs/world/species/INIT_<SPECIES>.md`. Created once in Phase 2 and never modified afterward. These are the canonical year-zero records.

```
# 1. Overview              — ≤512 chars. Species name and defining trait.
# 2. Origin                — How the species came to be (respects world cosmology).
# 3. Physical Description  — Physiology, distinguishing features, lifespan range.
# 4. Population            — Year-zero population count and distribution by location.
# 5. Culture               — Social structure, technology level, beliefs, language.
# 6. Relationships         — Awareness of and relations with other species.
```

**Required citations**:
- Section 2 must cite `PLANET.md`: target path `docs/world/PLANET.md`, section `2`.
- Section 4 must cite location files for each occupied territory.

## 5.2. Ongoing Species Format

Files at `docs/world/species/<SPECIES>.md`. Initialized in Phase 2, updated throughout Phases 3 and 4. This is the living record of a species' history.

```
# 1. Overview              — ≤512 chars. Current state summary (updated each block).
# 2. Founding              — Reference to INIT file. Citations to origin and year-zero state.
# 3. Era: Year XXXX-YYYY   — One section per timeline block. Contains notable events summary.
  ## 3.1. Notable Events    — High-signal events with citations to timeline files.
  ## 3.2. Population        — Population at end of era.
  ## 3.3. Territory         — Territorial state at end of era with location citations.
```

Era sections are numbered sequentially (3, 4, 5, ...) as blocks complete. Each era section cites the corresponding timeline file.

**Required citations**:
- Section 2 must cite the INIT file: target path `docs/world/species/INIT_<SPECIES>.md`.
- Each era's Notable Events must cite the timeline: target path `docs/world/history/YEAR_XXXX_YYYY.md` with the era section index.
- Territory subsections must cite location files.

## 5.3. Citation Requirements

Species files are central nodes in the citation graph. They must:
- Cite their INIT file (foundational link).
- Cite timeline files for notable events (back-references from Phase 4.2).
- Cite location files for territorial claims.
- Be cited BY timeline interval species subsections (forward references from Phase 4).
- Be cited BY character files for the species' members.

# 6. Character Files

## 6.1. Character File Format

Files at `docs/world/characters/<NAME>.md`. File names use the character name with spaces replaced by underscores. Created in Phase 3.1, updated throughout Phases 3 and 4.

```
# 1. Overview              — ≤512 chars. Name, species, status (alive/dead), defining role.
# 2. Biography
  ## 2.1. Birth             — Birth year, location, circumstances.
  ## 2.2. Background        — Early life, upbringing, formative events.
# 3. Era: Year XXXX-YYYY   — One section per time step in which the character is active.
  ## 3.1. Actions           — What the character did during this step.
  ## 3.2. Relationships     — Inter-character and inter-species interactions during this step.
# 4. Death                  — Death year, cause, legacy. Only present if dead.
```

Era sections are numbered sequentially (3, 4, 5, ...) as time steps complete. Section 4 (Death) is always the last section and is only added when the character dies.

## 6.2. Era Sections

After the Biography section, each character accumulates Era sections — one per time step in which they are active. Each Era section is a top-level numbered section:

```
# N. Era: Year XXXX-YYYY
## N.1. Actions
Narrative description of what the character did during this period.
(!SpecLite, docs/world/species/<SPECIES>.md)

## N.2. Relationships
Interactions with other characters during this period.
(!SpecLite, docs/world/characters/<OTHER_CHARACTER>.md)
```

Era sections are appended by the Character Lifecycle Agent (see (!SpecLite, docs/specs/AGENTS.md, 5)). The Character Timeline Integration node (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4)) then extracts cross-references from the latest Era section.

## 6.3. Lifecycle Sections

- **Birth (2.1)**: Always present. Created when the character file is first generated in Phase 3.1.
- **Era sections (3+)**: One per time step in which the character is alive. Added during Phase 3.1 by the Character Lifecycle Agent.
- **Death (last section)**: Added when the character dies (triggered by the chance_events node or organically in Phase 3.1). Contains cause of death and legacy summary.

## 6.4. Citation Requirements

Character files must:
- Cite their species file in section 2.1: target path `docs/world/species/<SPECIES>.md`.
- Cite their birth location in section 2.1: target path `docs/world/locations/natural/<LOCATION>.md` or `docs/world/locations/constructed/<LOCATION>.md`.
- Cite timeline files in each era section: target path `docs/world/history/YEAR_XXXX_YYYY.md` with the era section index.
- Be cited BY timeline interval character subsections.

# 7. Timeline Files

## 7.1. File Naming

Files at `docs/world/history/YEAR_XXXX_YYYY.md` where `XXXX` is the start year (zero-padded) and `YYYY` is the end year (exclusive, zero-padded). Padding width adapts to the stop year — if `stop_year >= 10000`, use 5-digit padding.

Examples with defaults (step_size=10, step_count=10, stop_year=2000):
- `YEAR_0000_0100.md` — Years 0 through 99.
- `YEAR_0100_0200.md` — Years 100 through 199.
- `YEAR_1900_2000.md` — Years 1900 through 1999 (final block).

## 7.2. Interval Structure

Each timeline file has the following structure:

```
# 1. Overview               — ≤512 chars. Year range and major theme of the era.
# 2. Year XXXX-YYYY         — First interval (one step_size period).
  ## 2.1. Species
    ### 2.1.1. <Species A>   — Narrative, population snapshot, citations.
    ### 2.1.2. <Species B>   — ...
  ## 2.2. Characters
    ### 2.2.1. <Character X> — Actions, status changes, citations.
    ### 2.2.2. <Character Y> — ...
  ## 2.3. Events             — Natural and unnatural events for this interval.
# 3. Year YYYY-ZZZZ         — Second interval.
  ## 3.1. Species
    ...
  ## 3.2. Characters
    ...
  ## 3.3. Events
    ...
```

Interval sections are numbered sequentially (2, 3, 4, ...) after the Overview. With step_count=10, there are 10 interval sections (2 through 11).

## 7.3. Citation Requirements

Timeline files are the most citation-dense documents in the world knowledge base:

- Every species subsection (e.g., 2.1.1) must cite the species file: target path `docs/world/species/<SPECIES>.md`.
- Every character subsection (e.g., 2.2.1) must cite the character file: target path `docs/world/characters/<NAME>.md`.
- Event entries must cite affected location files.
- Events affecting species must cite the species file.
- Character births must cite the birth location file.
- Character deaths must cite the character file.

# 8. SpecLite Compliance

All world documents must conform to SpecLite conventions to enable citation tracking and impact analysis.

## 8.1. Section Numbering

Every heading must have a numerical index in X.Y.Z format:
- `# 1. Overview` — top-level section.
- `## 2.1. Species` — sub-section.
- `### 2.1.1. Humans` — sub-sub-section.

The trailing dot after the index is optional. Indices must be sequential within their parent.

## 8.2. Citation Format

All cross-document references must use SpecLite inline citations:

The format is: open-paren, `!SpecLite`, comma, file path relative to project root, optional comma + section index, close-paren. Example target path: `docs/world/species/Humans.md`, optional section index: `3.1`. Informal references ("see the Humans file") are not permitted. See SpecLite's own documentation for the canonical citation syntax.

## 8.3. Overview Sections

Every world document must start with `# 1. Overview` containing a summary of ≤512 characters. The overview must not have sub-sections. It serves as the agent-readable summary when another agent uses `speclite_get` on the file.
