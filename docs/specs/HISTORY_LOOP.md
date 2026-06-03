# 1. Overview

Phase 3 of the LoreLite pipeline. The history loop runs repeatedly from year zero through the configured stop year, advancing time by `step_size` years per iteration. Each iteration executes three sub-phases sequentially — character lifecycle, species timeline, and events timeline — producing disjoint timeline fragments that accumulate for merging in Phase 4.

# 2. Loop Configuration

Loop timing is controlled by three config values from (!SpecLite, docs/specs/CONFIG.md, 3).

## 2.1. Step Size

The `step_size` parameter defines how many years each loop iteration covers. With the default of 10, each iteration generates narrative for a 10-year period (e.g., Year 0-9, Year 10-19, etc.).

The step size affects narrative granularity: smaller steps produce more detailed history at higher LLM cost; larger steps produce broader strokes more efficiently.

## 2.2. Step Count

The `step_count` parameter defines how many iterations accumulate before triggering a timeline merge (see (!SpecLite, docs/specs/TIMELINE_MERGE.md)). With the default of 10 and a `step_size` of 10, each merge block covers 100 years.

## 2.3. Stop Year

The `stop_year` parameter defines when the history loop terminates. The pipeline evaluates `current_year >= stop_year` after each merge block completes (see (!SpecLite, docs/specs/PIPELINE.md, 2.3)). With the default of 2000, the pipeline produces 20 timeline blocks (each covering 100 years).

## 2.4. Chance Accumulator Mechanics

The pipeline uses a probabilistic accumulator system to generate notable characters, natural/supernatural disasters, and character deaths. Each category has a configurable multiplier (see (!SpecLite, docs/specs/CONFIG.md, 8)).

### 2.4.1. Algorithm

Each time step, every accumulator is ticked:

1. `accumulator *= multiplier` — grow by the configured factor.
2. If `accumulator >= 1.01` (fixed threshold):
   a. Compute `chance = accumulator - 1.0` (e.g., 1.05 → 5% chance).
   b. Roll `random()`. If less than `chance`: **fire** the event and reset `accumulator = multiplier`.
   c. If the roll fails: **square** the accumulator (`accumulator = accumulator²`), creating escalating pressure that makes the next check increasingly likely.
3. If `accumulator < 1.01`: no check is performed this tick.

### 2.4.2. Reset Behavior

When an event fires, the accumulator resets to the category's multiplier value (not 1.0). This means one tick of growth is already embedded at reset, ensuring the accumulator begins growing again immediately.

### 2.4.3. Death Skip Behavior

When a character death accumulator fires but the LLM agent determines no character's death is narratively appropriate, the event is skipped and the accumulator is NOT reset. Instead it retains its pre-fire value multiplied by the multiplier, preserving the escalating pressure.

### 2.4.4. Categories

Nine accumulator categories are defined in (!SpecLite, docs/specs/CONFIG.md, 8): notable character creation, natural disasters at three scales (location, region, world), supernatural disasters at three scales, and character death by natural and unnatural causes.

# 3. Character Lifecycle

The Character Lifecycle Agent (see (!SpecLite, docs/specs/AGENTS.md, 5)) runs after the Chance Events node in each iteration. Its primary role is writing per-character narrative Era sections — describing what each active character does during the current time step. Characters are batched by species for efficient LLM invocation.

## 3.1. Character Generation

Proactive character creation is now handled by the `chance_events` node (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4)). The Character Lifecycle Agent only produces organic births when strongly narratively motivated. The agent considers:

- **Population context**: Species with larger populations are more likely to produce notable figures.
- **Event demand**: Periods of conflict, discovery, or upheaval call for new leaders, heroes, and villains.
- **Narrative gaps**: If a species has no active characters, the agent should consider generating one.
- **Prior events**: The agent uses `speclite_get` to read recent timeline entries and species files for context.

Each new character is defined with: name, species, birth year (within the current step), birth location (citing a location file), and an initial biographical sketch. A new file is created at `docs/world/characters/<NAME>.md` following (!SpecLite, docs/specs/WORLD_SCHEMA.md, 6.1).

## 3.2. Character Death

Proactive character death is now handled by the `chance_events` node (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4)). The agent may still organically write deaths into character Era sections when narratively motivated. The agent considers:

- **Lifespan**: Each species has typical lifespan ranges established in its INIT file. Characters approaching their species' expected age should be considered for natural death.
- **World events**: Wars, plagues, and disasters from prior steps may kill characters.
- **Narrative closure**: Characters whose story arcs are complete may die to make room for new figures.

When a character dies, their character file is updated with a death record: death year, cause of death, and a final summary of their legacy.

## 3.3. Character File Updates

The pipeline node (not the agent) writes character file changes:

- **New characters**: A new file is created with birth info, species citation, and initial biography. Proactive creation is triggered by the `chance_events` node.
- **Dead characters**: The existing file is updated with a death section. Proactive death is triggered by the `chance_events` node.
- **Living characters**: Era sections are appended by the Character Lifecycle Agent during its execution.

## 3.4. Character Timeline Integration

After the Character Lifecycle Agent writes Era sections, a mechanical (non-LLM) node extracts SpecLite citations from each character's latest Era section. This produces a cross-reference summary identifying which characters cited which locations, species, and other characters during the current step.

The cross-reference data is passed to downstream nodes (species_timeline, event_timeline) so they can incorporate character-driven narrative threads into the broader world narrative.

# 4. Species Timeline

The Species Timeline Agent (see (!SpecLite, docs/specs/AGENTS.md, 6)) runs second, constructing the narrative of what each species does during this step.

## 4.1. Per-Species Narrative

For each species with nonzero population, the agent generates a narrative covering the current `step_size` year interval. The narrative addresses:

- **Political developments**: Government changes, alliances, conflicts, treaties.
- **Territorial changes**: Expansion, contraction, migration, colonization.
- **Cultural events**: Religious movements, artistic achievements, philosophical shifts.
- **Technological progress**: Inventions, discoveries, infrastructure projects.
- **Inter-species interactions**: Trade, war, diplomacy, cultural exchange.
- **Key character actions**: What active characters of this species do during the interval.

Each species narrative must include a citation targeting the species file at path `docs/world/species/<SPECIES>.md`. Character actions must cite the corresponding character file at path `docs/world/characters/<NAME>.md`.

## 4.2. Population Tracking

Population tracking is mandatory for each species narrative. The agent outputs structured population data:

- **Start population**: Population at the beginning of the interval.
- **End population**: Population at the end of the interval.
- **Delta**: Net change.
- **Causes**: Breakdown of population change (births, deaths, migration, war casualties, plague, famine, etc.).

Population numbers must be consistent with prior steps. The agent uses `speclite_get` to read the species file for the last recorded population.

## 4.3. Species File Updates

After the agent produces its output, the pipeline appends a summary to each species' ongoing file. The summary includes notable events from this interval and the updated population count. These summaries cite the timeline block that will eventually contain the detailed narrative (forward reference — the citation target is written later during merge).

# 5. Events Timeline

The three Event Generator nodes (see (!SpecLite, docs/specs/AGENTS.md, 7)) run in parallel fan-out, each using the `events_model` (cheap/fast). They produce independent, disjoint timelines that may contradict one another — this is intentional. The Step Integration Agent (Phase 3.3f) reconciles them.

Probabilistic disasters are handled by `chance_events` (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4)). Character creation and death are now pressure signals, not direct outputs of any event agent.

## 5.1. Natural Events

Natural events arise from the planet's physical systems as established in `PLANET.md` (see (!SpecLite, docs/specs/WORLD_GEN.md, 2.2)). These include:

- Geological: earthquakes, volcanic eruptions, tsunamis, land shifts.
- Meteorological: hurricanes, droughts, floods, ice storms.
- Ecological: plagues, animal migrations, crop blights, species extinction.
- Astronomical: meteor impacts, eclipses, solar flares.

Natural events must cite the affected location files and reference any species or characters impacted. Not every step requires natural events — the agent calibrates frequency to be realistic for the planet's geology and climate.

## 5.2. Unnatural Events

Unnatural events are phenomena consistent with the world's cosmology but beyond natural explanation:

- In **magical** worlds: mana surges, wild magic zones, enchantment failures, magical creature emergences.
- In **divine** worlds: divine interventions, miracles, curses, prophetic fulfillments.
- In **scientific** worlds: unnatural events are typically absent unless the world has unexplained anomalies.
- In **other** cosmologies: whatever the world's rules permit.

Unnatural events must cite their cosmological justification from `PLANET.md` and affected locations/species.

# 6. SpecLite Integration

## 6.1. Prior Event Lookup

All three sub-phase agents use `speclite_get` to read previously generated documents for continuity. Key lookup patterns:

- Read the most recent completed timeline block to understand the current state of the world.
- Read species files for population numbers and recent history.
- Read character files for biographical context and active arcs.
- Read location files for geographic context when placing events.
- Use `speclite_see_impact` to discover which species/characters are connected to a location before generating events there.

## 6.2. Cross-Citation Requirements

All output from the history loop sub-phases must include SpecLite citations. The minimum citation requirements per output:

- **Character lifecycle output**: Each new character cites their species file and birth location. Each death cites the character file.
- **Species timeline output**: Each species narrative cites the species file. Character actions cite character files. Territorial references cite location files.
- **Events timeline output**: Each event cites affected locations, species, and characters.

# 7. Step Output

## 7.1. Disjoint Timeline Format

Each history loop iteration produces a `StepTimeline` dict containing the raw output from all three sub-phases:

```python
class StepTimeline(TypedDict):
    year_start: int                     # First year of this step
    year_end: int                       # Last year of this step (exclusive)
    character_additions: list[dict]     # New characters created
    character_deaths: list[dict]        # Characters who died
    species_narratives: dict[str, str]  # species_name → narrative markdown
    population_snapshots: dict[str, dict]  # species_name → {start, end, delta, causes}
    events: list[dict]                  # Natural and unnatural events
```

## 7.2. State Accumulation

The `StepTimeline` assembly is a two-stage process:

1. `event_integration` (Phase 3.3e): assembles a *partial* timeline from raw fan-out events and advances `current_year` / `step_index`. Stores the partial timeline in `_current_step_raw_timeline`. Does NOT append to `step_timelines`.

2. `step_integration` (Phase 3.3f): completes the timeline — replacing raw events with the integrated events list, adding `character_additions` and `character_deaths` — then appends to `step_timelines` and flushes to disk.

When `step_index` reaches `step_count`, the pipeline transitions to Phase 4 (see (!SpecLite, docs/specs/PIPELINE.md, 4.4)).

# 5.4. Planned vs. Reality Synthesis

The fan-out generators run without coordination, creating naturally disjoint timelines:

- `character_events_gen` generates what characters *planned* and attempted.
- `natural_events_gen` generates what the environment *did*.
- `unnatural_events_gen` generates what anomalous forces *did*.

The Step Integration Agent reads all three and synthesises the collision narrative: where did reality interrupt a character's plan? How did they react — recover, adapt, or abandon? This produces an organic "planned vs. reality interruption" dynamic without any explicit coordination mechanism during fan-out.

The integration agent's prompt explicitly tasks it to:
1. Identify each collision point between character plans and environmental/cosmic events.
2. Write character reactions as part of the integrated events.
3. Mark events by type: `character_plan`, `reality_interruption`, or `reaction`.
4. Ensure characters try to recover their narrative objects (goals, alliances, constructions) or pivot to new objectives.
