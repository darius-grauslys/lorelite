# 1. Overview

Phase 1 of the LoreLite pipeline. The World Architect Agent generates the foundational world in five steps: planet formation, region generation, region adjacency, location generation, and location adjacency. This phase runs once at pipeline start and produces the documents that all subsequent phases build upon.

# 2. World Formation

## 2.1. Cosmology Types

The world's cosmology defines the fundamental rules of reality. The agent selects or blends from the following archetypes based on the `cosmology_prompt` config value (see (!SpecLite, docs/specs/CONFIG.md, 4.2)):

- **Scientific** — The world formed through natural physical processes: stellar formation, accretion, plate tectonics, evolution. Magic does not exist. All phenomena have natural explanations.
- **Magical** — Magic is a fundamental force. The world may have formed naturally but magic permeates it. Ley lines, mana fields, magical biomes, and enchanted materials are real.
- **Divine** — The world was created by one or more deities with purpose and intent. Geography may reflect divine aesthetics or conflicts. Miracles are historical fact.
- **Other** — Any cosmology the agent invents: simulation theory, dream of a cosmic entity, emergent property of a mathematical structure, etc.

The chosen cosmology constrains all subsequent generation. If the world is scientific, Phase 2 cannot introduce magical species. If the world is divine, natural disasters may have theological significance. The cosmology type is recorded in `PLANET.md` section 2 and is authoritative for all downstream agents.

## 2.2. Planet Definition

The agent produces a single `PLANET.md` file following the format defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 3). This file describes:

- The world's name and any alternate names.
- Its formation story (cosmogony), consistent with the chosen cosmology.
- Physical properties: size, gravity, atmosphere, hydrosphere, number of moons/suns.
- Climate systems and seasonal patterns.
- Major geographic features: landmass distribution, ocean coverage, dominant terrain character (mountain types, desert zones, forest coverage, volcanic regions). **PLANET.md must NOT name any specific locations, settlements, or regions** — these are created in subsequent pipeline steps. Describe geographic character and distribution only (e.g., "vast volcanic mountain ranges dominate the northern hemisphere" rather than "The Ironspire Mountains in the north").
- Any world-level phenomena unique to this setting (e.g., a magic tide, a perpetual storm belt, divine barriers between continents).

# 3. Region Generation

## 3.1. Region Files

After `PLANET.md` is written, the World Architect Agent (Region Phase) reads the planet's geography section and all template files under `docs/templates/regions/` to generate region files at `docs/world/locations/regions/<NAME>.md`.

Each region represents a coherent geographic area of the planet (e.g. a continent, ocean, island chain, inland sea). Regions should divide the planet into meaningful geographic units — aim for the count specified by `num_regions` in the pipeline config (see (!SpecLite, docs/specs/CONFIG.md, 4.3)).

## 3.2. Template Citation Rule

Every region file must cite exactly one template from `docs/templates/regions/`. Either `(!SpecLite, docs/templates/regions/LAND_MASS.md)` or `(!SpecLite, docs/templates/regions/WATER_MASS.md)`. Citing zero or more than one template is a validation error — the write tool rejects the document.

## 3.3. Coverage Guarantee

At least one region must exist for every template file found in `docs/templates/regions/`. After the agent completes, the pipeline validates this and raises an error if any template is uncited. This ensures the world has both land and water representation.

## 3.4. Location Quota

Each region file must contain a `location_count: N` line in its Location Quota section (§5 of the region schema). This specifies how many natural locations belong to this region. The agent distributes locations across regions consistent with the planet's geography. Each quota must be a positive integer.

## 3.5. Planet-Region Citation Integration

After all regions are generated, the `planet_region_integration` pure-Python node appends a `# 7. Regions` section to `PLANET.md` that cites every generated region file:

```
# 7. Regions
The following geographic regions have been established from the planet's geography:
(!SpecLite, docs/world/locations/regions/Region_Name.md)
...
```

This creates bidirectional citations: region files cite `PLANET.md §5` (Geography), and `PLANET.md §7` cites all regions. Downstream agents reading `PLANET.md` can discover all established regions via SpecLite traversal.

This step runs after `region_gen` and before `region_adjacency`. It performs no LLM calls and makes no state mutations — it only appends to the `PLANET.md` file on disk.

# 4. Adjacency Integration

## 4.1. Region Adjacency

After all regions are generated, the Region Adjacency integration step reads every region file and determines which regions share a geographic boundary or meaningful transition zone. For each region, it appends a `# 6. Adjacency` section listing adjacent region citations. Rules: no region may list itself as adjacent. Any other adjacency link is valid — topology is not verified at this time.

## 4.2. Location Adjacency

After all locations are generated, the Location Adjacency integration step reads every location file and determines geographic adjacency. A location's region membership (read from its region citations) and the region adjacency graph together guide adjacency determination. For each location, it appends a `# 6. Adjacency` section listing adjacent location citations. Rules: no location may list itself as adjacent. Any other adjacency link is valid.

# 5. Natural Locations

## 5.1. Location Generation

After regions are created, the agent generates natural location files. Each location represents a distinct geographic feature, biome, or landmark that could sustain habitation or serve as a narrative anchor. The agent decides the count based on region quotas and the planet's geography — a planet with many continents and varied terrain warrants more locations than a simple water-world.

Locations should cover a range of types: forests, deserts, mountain ranges, river valleys, coastlines, islands, caves, volcanic regions, tundra, swamps, and any cosmology-specific features (e.g., a ley line nexus, a divine garden, an anomalous zone).

Each location must cite at least one region from `docs/world/locations/regions/` in its Geography section. The citation format is `(!SpecLite, docs/world/locations/regions/<RegionName>.md, 2)`. The write tool rejects location files with no region citation.

Each location file must cite `PLANET.md` to establish its geographic context within the world.

## 5.2. Location Cap

The number of generated locations must not exceed `max_locations` from the pipeline config (see (!SpecLite, docs/specs/CONFIG.md, 4.1)). The default cap is 256. The agent should aim for a count that provides sufficient geographic diversity without overwhelming later phases. A reasonable heuristic is 20-80 locations for most worlds.

## 5.3. Location File Schema

Each natural location file follows the format defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.1). At minimum, each file contains:

- An overview describing the location in ≤512 characters.
- Geographic details: terrain type, climate, notable features.
- Resources: what the land provides (water, minerals, arable soil, game, magical resources).
- Habitability assessment: how suitable for sapient settlement.
- A citation to `PLANET.md` for geographic placement.

# 6. Agent Behavior

## 6.1. Input

The World Architect Agent receives:

- `config.cosmology_prompt` — Optional flavor guidance. If empty, the agent has full creative freedom.
- The agent is constrained to describe geographic character only in `PLANET.md §5` — no named locations, regions, or settlements may appear. These are created by downstream nodes (`region_gen`, `location_gen`).
- `config.max_locations` — The location cap.
- `config.num_regions` — Target region count.
- No prior world state (this is the first phase).

## 6.2. Output

The agent produces structured output that the pipeline node parses into:

- One `docs/world/PLANET.md` file.
- `R` region files at `docs/world/locations/regions/<REGION_NAME>.md`.
- `N` location files at `docs/world/locations/natural/<LOCATION_NAME>.md` where `N <= max_locations`.

All output must be SpecLite-compliant per (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8).

## 6.3. State Mutations

After Phase 1, the pipeline state is updated:

- `planet_file` ← path to the generated `PLANET.md`.
- `region_files` ← list of paths to all generated region files.
- `location_files` ← list of paths to all generated natural location files.
- `current_year` ← `0` (initialized for Phase 2).
