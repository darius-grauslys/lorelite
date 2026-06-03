# 1. Overview

Defines all agent roles in the LoreLite pipeline. Each agent is an LLM invocation with a specific system prompt, tool access, input context, and output contract. Agents use SpecLite tools to build context from previously generated world documents before producing their output.

# 2. Agent Architecture

## 2.1. Tool Access

All agents have access to the following SpecLite MCP tools for reading the world knowledge base:

- `speclite_get` — Retrieve content from any spec or world document by citation target. Used to read planet data, species records, character files, prior timeline entries, and location descriptions.
- `speclite_see_impact` — Trace the reverse citation graph from a document or section. Used to discover what other documents reference a given species, character, or event.

Agents do NOT have write access to SpecLite. All file writes are performed by the pipeline node functions after receiving agent output. This ensures the pipeline controls the citation graph structure.

## 2.2. Context Building

Before generating output, agents use `speclite_get` to load relevant world state into their context window. The pipeline node provides a list of suggested citation targets based on the current state (e.g., all active species files, recently active characters, the planet file). The agent may request additional context via tool calls during generation.

Context building follows a pull model: agents request what they need rather than receiving the entire world state. This keeps context windows manageable as the world grows.

## 2.3. Output Recording

Agent output is structured text (typically markdown). The pipeline node function parses agent output, writes it to the appropriate `./docs/world/` files following the schemas defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md), and updates the pipeline state with new file paths. Citations within agent-generated content are validated by the pipeline before writing.

# 3. World Architect Agent

**Phase**: 1 — World Generation (see (!SpecLite, docs/specs/WORLD_GEN.md))

**Role**: Creates the foundational world — its cosmology, planet, and natural geography.

**Input context**: The `cosmology_prompt` from config (see (!SpecLite, docs/specs/CONFIG.md, 4.2)). If empty, the agent chooses freely.

**Output contract**:
- One `PLANET.md` file defining the world's formation, cosmology, geography, and climate systems.
- Up to `max_locations` natural location files, each describing a geographic feature, biome, or region.

**Prompt guidance**: The agent should produce a world that can sustain multiple sapient species and thousands of years of history. Locations should be distributed across varied terrain types to support diverse civilizations.

**Location naming constraint**: The planet document (`PLANET.md`) must not contain any named locations, settlements, or regions. The Geography section (§5) describes terrain character and distribution only. Named geographic entities are created by `region_gen` and `location_gen` in subsequent steps.

# 4. Narrative Seed Agent

**Phase**: 2 — Seed Narrative (see (!SpecLite, docs/specs/SEED_NARRATIVE.md))

**Role**: Defines the mortal races and the canonical year zero — the moment recorded history begins.

**Input context**: Uses `speclite_get` to read `PLANET.md` and all natural location files from Phase 1.

**Output contract**:
- One `INIT_<SPECIES>.md` per species — the year-zero snapshot defining origin, starting population, culture, and initial territory.
- One `<SPECIES>.md` per species — the ongoing species record initialized with year-zero data.

**Prompt guidance**: Species should be grounded in the world's cosmology. Their origins should make sense given the planet's formation story. Initial populations should be distributed across locations, and inter-species awareness should be established where geographically plausible.

# 5. Character Lifecycle Agent

**Phase**: 3.1 — Character Lifecycle (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 3))

**Role**: Writes per-character narrative Era sections for each active character during the current time step. Characters are batched by species for efficient LLM invocation. The agent MAY organically introduce births or deaths in its narrative when strongly motivated by story context, but this is not its primary role — dedicated chance-gated nodes handle probabilistic character creation and death.

**Input context**: Uses `speclite_get` to read active character files, species files (for population context), and the most recent timeline block. Receives `active_characters` list from state.

**Output contract**:
- Per-character ERA section data (actions, relationships) for each active character, staged in `_step_era_data` (in-memory — NOT written to disk here).
- Optional organic birth and death proposals in `_step_organic_births_pending` / `_step_organic_deaths_pending`. These are proposals reviewed by the Step Integration Agent — not guaranteed.

**Filesystem responsibility**: None. All character file writes are deferred to step_integration (Phase 3.3f).

**Prompt guidance**: Character creation should be driven by narrative significance — leaders, inventors, conquerors, prophets, artists. Not every person is tracked, only those who shape history. Deaths should respect species lifespan norms and world events (wars, plagues, natural disasters). The agent should consider population scale from species files to calibrate character emergence rates.

# 5B. Chance Events Agent

**Phase**: 3.0 — Chance Events (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4))

**Role**: When a chance accumulator fires, a dedicated sub-agent is invoked to generate the corresponding event. The Chance Events node contains multiple sub-agent prompts — one per event category.

**Sub-agents** (disaster events only):
- **Natural Disaster (location/region/world)**: Generates a natural disaster at the appropriate scale. Scope-aware prompt guidance ensures localized events differ from global catastrophes.
- **Supernatural Disaster (location/region/world)**: Generates a supernatural event consistent with the world's cosmology. Must cite PLANET.md for justification.

**Pressure signals** (no LLM invoked):
- **Notable Character Creation**: When the accumulator fires, `_pressure_spawn_character` is incremented. No agent runs. The Step Integration Agent (Phase 3.3f) receives the signal and creates the character during synthesis.
- **Character Death (natural/unnatural)**: When the accumulator fires, `_pressure_kill_natural` or `_pressure_kill_unnatural` is incremented. No agent runs. The Step Integration Agent decides which character to kill (if any) during synthesis.

This design keeps the chance_events node cheap (no character LLM calls) and centralises all character file I/O in step_integration.

**Input context**: All sub-agents receive current_year, step_size, active_characters, species list, location files, and recent timeline blocks via the user prompt. They use `speclite_get` to read detailed world documents.

**Output contract**: Each sub-agent returns a single JSON object specific to its event type.

# 5C. Character Timeline Integration

**Phase**: 3.1b — Character Timeline Integration (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4))

**Role**: Mechanically extracts SpecLite citations from the latest Era section of each active character file. This is NOT an LLM agent — it is purely regex-based.

**Input context**: Reads character files directly from disk. Uses `active_characters` and `character_files` from pipeline state.

**Output contract**: A cross-reference dict mapping each character name to the characters, species, locations, and other documents they cited in their latest Era section.

# 6. Species Timeline Agent

**Phase**: 3.2 — Species Timeline (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 4))

**Role**: Constructs the narrative of what each species does during the current time step, including population changes.

**Input context**: Uses `speclite_get` to read all species files, active character files (for key figures), planet/location data (for territorial context), and prior timeline entries (for continuity). Receives the character lifecycle output from Phase 3.1.

**Output contract**:
- Per-species narrative covering: political developments, territorial changes, cultural events, technological progress, inter-species interactions, and population numbers (start/end for the interval).
- Each species narrative section must include citations to the species file and any relevant character files.

**Prompt guidance**: Narratives should build on prior events. An empire expanding in the last step shouldn't suddenly collapse without cause. Population changes should reflect births, deaths, migration, and conflict. The agent should output population numbers as structured data (start count, end count, delta, cause of delta).

# 7. Event Generation Agents

**Phase**: 3.3 — Events Timeline (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 5))

## 7.1. Event Allocation (Phase 3.3a)

**Role**: Pure-Python node. No LLM invoked. Samples organic event counts for the current time step by drawing a random integer from each configured `[min, max]` limit.

**Output**: Sets `_alloc_natural_count`, `_alloc_unnatural_count`, `_alloc_character_count` in state.

## 7.2. Natural Events Generator (Phase 3.3b)

**Role**: Spawns `_alloc_natural_count` ReAct agents in parallel (via `asyncio.gather`), each generating exactly ONE natural event. If the count is zero, returns immediately.

**Input context**: Each agent receives `current_year`, `step_size`, available locations, species, and `step_notable_events`. Uses `speclite_get` to read PLANET.md geography before generating.

**Output contract**: Each agent returns one event with: `year`, `location`, `event_type: "natural"`, `description`, `affected_species`, `affected_characters`.

**Prompt guidance**: Natural events arise from the planet's physical systems — geology, meteorology, ecology, astronomy. Calibrate frequency to be realistic: a quiet decade may produce zero events.

## 7.3. Unnatural Events Generator (Phase 3.3c)

**Role**: Same parallel pattern as 7.2 for unnatural/supernatural events.

**Output contract**: Each agent returns one event with `event_type: "unnatural"`. Events must be consistent with the world's cosmology (cite PLANET.md §2 for justification).

**Prompt guidance**: Unnatural events include magical phenomena, divine interventions, anomalous occurrences. Must be grounded in the established cosmology.

## 7.4. Character Events Generator (Phase 3.3d)

**Role**: Spawns `_alloc_character_count` ReAct agents in parallel, each generating ONE character-driven historical event. If `active_characters` is empty, skips entirely.

**Input context**: Each agent receives `active_characters`, `current_year`, `step_size`, and `step_notable_events`. Must read the chosen character's file via `speclite_get` before writing the event.

**Output contract**: Each agent returns one event with: `year`, `location`, `event_type: "character"`, `character` (primary actor from `active_characters`), `description`, `affected_species`, `affected_characters`.

**Prompt guidance**: Character events represent things characters DO — alliances, discoveries, conquests, betrayals, accomplishments. Distinct from character creation (birth) and death which are handled by the chance system.

## 7.5. Event Integration (Phase 3.3e)

**Role**: Pure-Python fan-in node. No LLM invoked. Collects `_gen_natural_events`, `_gen_unnatural_events`, `_gen_character_events`, and chance disaster events from state. Assembles a *partial* `StepTimeline` (without character data or integrated events) stored as `_current_step_raw_timeline`. Advances `current_year` and `step_index`. Does NOT append to `step_timelines` — that is delegated to `step_integration`.

## 7.6. Step Integration Agent (Phase 3.3f)

**Phase**: 3.3f — Step Integration (see (!SpecLite, docs/specs/HISTORY_LOOP.md, 5.4))

**Role**: The per-step integration agent. Runs after every `event_integration` fan-in. Uses `integration_model` (the more capable configured model).

**Narrative mandate — Planned vs. Reality Interruption**: The three fan-out generators run independently and may produce contradictory timelines. Character events represent what characters *planned*. Natural and unnatural events represent what *reality* did. The integration agent finds every collision — where reality interrupted a plan — and synthesises a coherent narrative where characters react: trying to recover their goals, adapting, or abandoning and pivoting entirely.

**Input context**: Receives the full `_current_step_raw_timeline` (raw fan-out events labelled by source), species narratives, `_step_era_data` (lifecycle ERA drafts), `_step_organic_births_pending`, `_step_organic_deaths_pending`, and chance pressure signals (`_pressure_spawn_character`, `_pressure_kill_natural`, `_pressure_kill_unnatural`). Uses `speclite_get` to read species, character, and location files.

**Output contract**:
- `integrated_events`: A new events list replacing the raw fan-out events. Each event has a type of `natural`, `unnatural`, `character`, `character_plan`, `reality_interruption`, or `reaction`.
- `new_characters`: Characters spawned in response to pressure signals (or organic narrative demand).
- `died_characters`: Characters killed in response to pressure signals (or organic narrative demand).
- `era_sections`: Final ERA sections for active characters, rewritten to incorporate reality interruptions.

**Filesystem responsibility**: This is the **only** node that writes character files. It writes ERA sections, new character files, and death records for the step. All other nodes upstream perform zero character file I/O.

**Chance pressure signal semantics**: The agent is obligated to honour `_pressure_spawn_character` signals (one new character per fire). For death signals, if no character's death is narratively appropriate, a single signal may be skipped; the signal itself is not carried forward (the accumulator handles re-escalation).

# 8. Timeline Merger Agent

**Phase**: 4 — Timeline Merge (see (!SpecLite, docs/specs/TIMELINE_MERGE.md, 2))

**Role**: Takes the `step_count` disjoint step timelines (each containing character, species, and event data) and merges them into a single coherent narrative block.

**Input context**: Receives all `step_timelines` from the current block accumulator. Uses `speclite_get` to read species and character files for consistency checking.

**Output contract**:
- A single merged timeline markdown document with one interval subsection per time step. Each interval contains Species and Character subsections with properly structured sub-sections and citations per (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7.2).

**Prompt guidance**: The merger must resolve contradictions between the three sub-phase outputs. If the event timeline describes a flood destroying a city, but the species timeline doesn't mention it, the merger must reconcile. Chronological ordering must be preserved. Cross-species interactions implied by geographic overlap should be made explicit.

# 9. Post-Merger Review Agent

**Phase**: 4.1 — Post-Merger Review (see (!SpecLite, docs/specs/TIMELINE_MERGE.md, 4))

**Role**: Reviews the merged timeline and produces commentary on species interactions and character arcs that the merger may have missed or underemphasized.

**Input context**: Receives the `draft_merge` from the Timeline Merger Agent. Uses `speclite_get` on species and character files for full biographical/historical context.

**Output contract**:
- Review comments organized by species and by character. Each comment identifies a gap, inconsistency, or missed connection in the merged timeline, with a suggested addition or correction.

**Prompt guidance**: This agent acts as an editor. It should look for: missed inter-species consequences (e.g., one species' famine should affect trade partners), character arcs that lack closure within the block, population numbers that don't add up, and events that should have had downstream effects but didn't.

# 10. Final Consolidation Agent

**Phase**: 4.2 — Final Consolidation (see (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5))

**Role**: Integrates the review comments into the draft merge to produce the final timeline block, and injects back-citations into species and character files.

**Input context**: Receives `draft_merge` and `review_comments`. Uses `speclite_get` on species and character files that need back-citation updates.

**Output contract**:
- The finalized timeline block markdown ready for writing to `./docs/world/history/YEAR_XXXX_YYYY.md`.
- A list of back-citation updates: patches to apply to species and character files that reference notable events from this block.

**Prompt guidance**: The consolidation should be surgical — integrate review comments without rewriting the entire narrative. Back-citations should only be added for genuinely notable events (wars, regime changes, discoveries, character deaths), not routine population updates.

# 11. Location Construction Agent

**Phase**: 4.3 — Location Construction Analysis (see (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6))

**Role**: Analyzes the finalized timeline block to detect constructed locations — cities, fortifications, temples, roads, ports, or any deliberate infrastructure built by species or characters during the block's time span.

**Input context**: Reads the finalized timeline block via `speclite_get`. Also reads species files and character files for context on who built what and why.

**Output contract**:
- A list of constructed locations, each with: name, type (city, fortress, temple, port, etc.), builder species, builder character (if applicable), construction year, geographic location (referencing a natural location file), and description.
- Each constructed location produces a new file in `docs/world/locations/constructed/`.

**Prompt guidance**: Not every time block produces constructed locations. The agent should only create entries for locations that are narratively significant — a new capital city, a great wall, a sacred temple. The agent should cross-reference natural location files to place constructions geographically. Constructed locations must cite the timeline entry that describes their construction and the species/character responsible.
