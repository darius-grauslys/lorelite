# 1. Overview

Defines the LangGraph directed graph that orchestrates LoreLite's world generation pipeline. Specifies the concrete state schema (TypedDict), node definitions, edge routing, conditional logic, loop control, and error handling integration. This is the authoritative reference for pipeline execution order.

# 2. Graph Topology

The pipeline is a LangGraph `StateGraph` with nodes representing agent invocations and edges representing phase transitions. The graph contains one loop (the history loop) governed by conditional edges.

## 2.1. Node Definitions

Each node is a Python function that receives the full `LoreLiteState`, invokes one or more agents as defined in (!SpecLite, docs/specs/AGENTS.md), writes output to the filesystem, and returns state mutations.

| Node ID | Phase | Agent(s) Invoked | Spec |
|---------|-------|------------------|------|
| `world_gen` | 1.1 | World Architect (Planet Phase) | (!SpecLite, docs/specs/WORLD_GEN.md) |
| `region_gen` | 1.2 | World Architect (Region Phase) | (!SpecLite, docs/specs/WORLD_GEN.md, 3) |
| `planet_region_integration` | 1.25 | None (pure Python) | (!SpecLite, docs/specs/WORLD_GEN.md, 3.5) |
| `region_adjacency` | 1.3 | Region Adjacency | (!SpecLite, docs/specs/WORLD_GEN.md, 4) |
| `location_gen` | 1.4 | World Architect (Location Phase) | (!SpecLite, docs/specs/WORLD_GEN.md, 5) |
| `location_adjacency` | 1.5 | Location Adjacency | (!SpecLite, docs/specs/WORLD_GEN.md, 4) |
| `seed_narrative` | 2 | Narrative Seed | (!SpecLite, docs/specs/SEED_NARRATIVE.md) |
| `chance_events` | 3.0 | Chance Events | (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) |
| `character_lifecycle` | 3.1 | Character Lifecycle | (!SpecLite, docs/specs/HISTORY_LOOP.md, 3) |
| `character_timeline_integration` | 3.1b | None (pure Python) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4) |
| `species_timeline` | 3.2 | Species Timeline | (!SpecLite, docs/specs/HISTORY_LOOP.md, 4) |
| `event_allocation` | 3.3a | None (pure Python) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) |
| `natural_events_gen` | 3.3b | Event Generator (Natural) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) |
| `unnatural_events_gen` | 3.3c | Event Generator (Unnatural) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) |
| `character_events_gen` | 3.3d | Event Generator (Character) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) |
| `event_integration` | 3.3e | None (pure Python) | (!SpecLite, docs/specs/HISTORY_LOOP.md, 5) |
| `step_integration` | 3.3f | Step Integration | (!SpecLite, docs/specs/AGENTS.md, 7.6) |
| `timeline_merge` | 4 | Timeline Merger | (!SpecLite, docs/specs/TIMELINE_MERGE.md, 2) |
| `post_merger_review` | 4.1 | Post-Merger Review | (!SpecLite, docs/specs/TIMELINE_MERGE.md, 4) |
| `final_consolidation` | 4.2 | Final Consolidation | (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5) |
| `location_construction` | 4.3 | Location Construction | (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6) |

## 2.2. Edges

Sequential (unconditional) edges define the fixed execution order within phases:

- `START` → `world_gen`
- `world_gen` → `region_gen`
- `region_gen` → `planet_region_integration`
- `planet_region_integration` → `region_adjacency`
- `region_adjacency` → `location_gen`
- `location_gen` → `location_adjacency`
- `location_adjacency` → `seed_narrative`
- `seed_narrative` → `chance_events`
- `chance_events` → `character_lifecycle`
- `character_lifecycle` → `character_timeline_integration`
- `character_timeline_integration` → `species_timeline`
- `species_timeline` → `event_allocation`
- `event_allocation` → `natural_events_gen` (parallel branch)
- `event_allocation` → `unnatural_events_gen` (parallel branch)
- `event_allocation` → `character_events_gen` (parallel branch)
- `natural_events_gen` → `event_integration` (fan-in)
- `unnatural_events_gen` → `event_integration` (fan-in)
- `character_events_gen` → `event_integration` (fan-in)
- `event_integration` → `step_integration`
- `timeline_merge` → `post_merger_review`
- `post_merger_review` → `final_consolidation`
- `final_consolidation` → `location_construction`
- `location_construction` → `check_stop_year` (conditional, see (!SpecLite, docs/specs/PIPELINE.md, 2.3))

## 2.3. Conditional Edges

Two conditional routing points control the loop:

**check_block_complete**: After `step_integration`, evaluates whether `step_count` iterations have accumulated. `step_index` was already incremented by `event_integration`, so the comparison is correct.
- If `step_index < step_count`: route to `chance_events` (continue loop).
- If `step_index >= step_count`: route to `timeline_merge` (begin merge phase).

**check_stop_year**: After `location_construction`, evaluates whether the stop year has been reached.
- If `current_year < stop_year`: route to `chance_events` (next block).
- If `current_year >= stop_year`: route to `END`.

# 3. State Schema

All state is carried in a single `LoreLiteState` TypedDict passed through LangGraph's state management. Agents receive this state and return partial updates.

## 3.1. LoreLiteConfig TypedDict

Embedded configuration, loaded once at pipeline start from the config file defined in (!SpecLite, docs/specs/CONFIG.md, 2).

```python
class LoreLiteConfig(TypedDict):
    stop_year: int              # Default: 2000
    step_size: int              # Default: 10
    step_count: int             # Default: 10
    max_locations: int          # Default: 256
    cosmology_prompt: str       # Default: ""
    model: str                  # Required — default for all phases
    events_model: str           # Default: "" (falls back to model)
    integration_model: str      # Default: "" (falls back to model)
    temperature: float          # Default: 0.7
    max_retries: int            # Default: 3
    backoff_base_seconds: int   # Default: 8
    failure_behavior: str       # Default: "halt"
```

## 3.2. LoreLiteState TypedDict

The complete pipeline state. Fields are grouped by concern in (!SpecLite, docs/specs/PIPELINE.md, 3.3), (!SpecLite, docs/specs/PIPELINE.md, 3.4), (!SpecLite, docs/specs/PIPELINE.md, 3.5), and (!SpecLite, docs/specs/PIPELINE.md, 3.6).

```python
class LoreLiteState(TypedDict):
    # Config (immutable after load)
    config: LoreLiteConfig

    # World state (paths to generated files)
    planet_file: str
    region_files: list[str]
    location_files: list[str]
    species_files: dict[str, str]
    character_files: dict[str, str]
    constructed_location_files: list[str]

    # Loop control
    current_year: int
    step_index: int
    block_index: int

    # Accumulators (cleared each block)
    step_timelines: list[StepTimeline]
    draft_merge: str
    review_comments: str
    step_notable_events: str

    # Tracking
    active_characters: list[str]
    completed_blocks: list[str]

    # Chance accumulators
    chance_accumulators: dict[str, float]

    # --- Event generation scratch fields (fan-out / fan-in) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.6).
    _alloc_natural_count: int
    _alloc_unnatural_count: int
    _alloc_character_count: int
    _gen_natural_events: list[dict]
    _gen_unnatural_events: list[dict]
    _gen_character_events: list[dict]
    _chance_new_events: list[dict]        # disaster events from chance_events sub-agents

    # --- Species timeline scratch (set by species_timeline) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.2b).
    _step_species_narratives: dict[str, str]
    _step_population_snapshots: dict[str, dict]

    # --- Character cross-references (set by character_timeline_integration) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.2c).
    _character_cross_references: dict[str, dict]

    # --- Chance pressure signals (set by chance_events, consumed by step_integration) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.7).
    _pressure_spawn_character: int
    _pressure_kill_natural: int
    _pressure_kill_unnatural: int

    # --- Lifecycle staging fields (set by character_lifecycle, consumed by step_integration) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.8).
    _step_era_data: dict[str, dict]
    _step_organic_births_pending: list[dict]
    _step_organic_deaths_pending: list[dict]

    # --- Integration staging (set by event_integration, completed by step_integration) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.9).
    _current_step_raw_timeline: dict

    # --- Step output fields (set by step_integration) ---
    # Implements (!SpecLite, docs/specs/PIPELINE.md, 3.3g).
    _step_character_additions: list[dict]
    _step_character_deaths: list[dict]
```

## 3.3. World State Fields

- `planet_file`: Path to `docs/world/PLANET.md`. Set once during Phase 1.
- `region_files`: Paths to all region files under `docs/world/locations/regions/`. Set during Phase 1.2 by `region_gen`.
- `location_files`: Paths to all natural location files under `docs/world/locations/natural/`. Set during Phase 1.
- `species_files`: Map of species name to file path under `docs/world/species/`. Keys added during Phase 2, files updated during Phase 3.
- `character_files`: Map of character name to file path under `docs/world/characters/`. Keys added/removed during Phase 3.1.
- `constructed_location_files`: Paths to location files under `docs/world/locations/constructed/`. Appended during Phase 4.3.

## 3.4. Loop Control Fields

- `current_year`: The current simulation year. Starts at `0`, incremented by `step_size` each history loop iteration.
- `step_index`: Zero-based index within the current merge block. Ranges `[0, step_count)`. Reset to `0` after each merge.
- `block_index`: Zero-based index of the current output block. Incremented after each merge completes.

## 3.5. Accumulator Fields

- `step_timelines`: List of `StepTimeline` dicts produced by each history loop iteration within the current block. Cleared after merge. Each entry contains the character, species, and event timeline fragments for one step.
- `draft_merge`: The initial merged timeline markdown produced by the Timeline Merger Agent. Consumed by `post_merger_review`.
- `review_comments`: Comments from the Post-Merger Review Agent. Consumed by `final_consolidation`.
- `step_notable_events`: String of notable events for the current step. Used by event generation nodes.
- `active_characters`: Names of currently living characters. Updated each iteration by the Character Lifecycle Agent.
- `completed_blocks`: Paths to all finalized timeline files (e.g., `docs/world/history/YEAR_0000_0099.md`). Append-only.
- `chance_accumulators`: Map of category name to current accumulator value. Ticked each history loop iteration by the `chance_events` node. See (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4).

## 3.6. Event Fan-Out Scratch Fields

These fields coordinate the fan-out event generation sub-pipeline (nodes 3.3a–3.3e):

- `_alloc_natural_count`: Number of natural organic events to generate this step. Set by `event_allocation`, consumed by `natural_events_gen`.
- `_alloc_unnatural_count`: Number of unnatural organic events to generate this step.
- `_alloc_character_count`: Number of character-driven events to generate this step.
- `_gen_natural_events`: List of natural event dicts produced by `natural_events_gen`. Consumed by `event_integration`.
- `_gen_unnatural_events`: List of unnatural event dicts produced by `unnatural_events_gen`.
- `_gen_character_events`: List of character-driven event dicts produced by `character_events_gen`.
- `_chance_new_events`: List of disaster event dicts produced by LLM sub-agents in `chance_events`. Consumed by `event_integration` (folded into the partial timeline) and by `character_timeline_integration` (for the notable-events summary).

All seven fields are ephemeral per-step scratch.

**Important**: every field consumed across node boundaries via `state.get("_field")` MUST be a registered key in `LoreLiteState`. Returning a key from a node that is not in the TypedDict silently drops it — LangGraph with `StateGraph(LoreLiteState)` creates per-key channels only for TypedDict-declared fields.

## 3.2b. Species Timeline Scratch Fields

Set by `species_timeline` (Phase 3.2), consumed by `event_integration` to populate the partial `StepTimeline`:

- `_step_species_narratives`: Dict mapping species name → narrative markdown.
- `_step_population_snapshots`: Dict mapping species name → `{start, end, delta, causes}`.

## 3.2c. Character Cross-Reference Field

Set by `character_timeline_integration` (Phase 3.1b):

- `_character_cross_references`: Dict mapping character name → `{characters_cited, species_cited, locations_cited, era_text}`. Used internally by the node and available for downstream inspection.

## 3.3g. Step Output Fields

Set by `step_integration` (Phase 3.3f) after character file writes are complete:

- `_step_character_additions`: List of new character dicts created this step.
- `_step_character_deaths`: List of character death dicts processed this step.

## 3.7. Chance Pressure Signal Fields

Integer counters incremented by `chance_events` (Phase 3.0) when a character-related accumulator fires. No LLM agent is invoked for character events at this stage. These signals are consumed by `step_integration` (Phase 3.3f) as narrative pressure.

- `_pressure_spawn_character`: Number of `notable_character_creation` accumulator fires this step.
- `_pressure_kill_natural`: Number of `character_death_natural` accumulator fires this step.
- `_pressure_kill_unnatural`: Number of `character_death_unnatural` accumulator fires this step.

All three reset to `0` at the start of each step (they are not persistent across steps).

## 3.8. Lifecycle Staging Fields

In-memory staging buffers set by `character_lifecycle` (Phase 3.1) and consumed by `step_integration` (Phase 3.3f). No character file I/O occurs until `step_integration` runs.

- `_step_era_data`: Dict mapping character name → ERA section data (`{actions, relationships, species}`). Produced by the Character Lifecycle Agent, rewritten by the integration agent before writing to disk.
- `_step_organic_births_pending`: Proposed organic character births from the lifecycle agent. The integration agent accepts or rejects each proposal.
- `_step_organic_deaths_pending`: Proposed organic character deaths from the lifecycle agent. The integration agent accepts or rejects each proposal.

## 3.9. Integration Staging Field

- `_current_step_raw_timeline`: Partial `StepTimeline` assembled by `event_integration`. Contains raw fan-out events (with `_source` provenance tags), species narratives, and population snapshots. `character_additions`, `character_deaths`, and the final integrated events list are populated by `step_integration` before the timeline is appended to `step_timelines`.

# 4. Phase Flow

## 4.1. Phase 1 to Phase 2

Phase 1 runs in six steps. `world_gen` generates PLANET.md and sets `planet_file`. `region_gen` reads PLANET.md and all templates under `docs/templates/regions/`, then writes region files to `docs/world/locations/regions/` and sets `region_files`. `planet_region_integration` is a pure-Python node that appends a Regions section to PLANET.md citing every generated region file. This creates bidirectional citations before adjacency processing begins. `region_adjacency` reads region files and appends adjacency citations to each. `location_gen` reads region files and planet context, then writes natural location files to `docs/world/locations/natural/` and sets `location_files`; each location must cite at least one region. `location_adjacency` reads location and region files and appends adjacency citations to each location. After all six steps, the edge to `seed_narrative` is unconditional. The Narrative Seed Agent uses `speclite_get` to read planet, region, and location data produced in Phase 1.

## 4.2. Phase 2 to Phase 3

After `seed_narrative` completes, the state contains initial `species_files` and `current_year = 0`. The edge to `chance_events` begins the history loop.

## 4.3. Phase 3 Loop

The history loop iterates through sub-phases sequentially:

1. `chance_events` ticks all accumulators. Disaster fires invoke LLM sub-agents and produce `_chance_new_events`. Character creation and death fires increment pressure signal integers (`_pressure_spawn_character`, `_pressure_kill_natural`, `_pressure_kill_unnatural`) with no LLM invocation.

2. `character_lifecycle` generates per-character ERA section data and organic birth/death proposals, storing them in memory as `_step_era_data`, `_step_organic_births_pending`, `_step_organic_deaths_pending`. No files are written.

3. `character_timeline_integration` reads `_step_era_data` (not disk) and builds the `step_notable_events` summary.

4. `species_timeline` produces species narratives from species files and `step_notable_events` only — no character file reads.

5. `event_allocation` randomly samples event counts.

6. Three generator nodes (`natural_events_gen`, `unnatural_events_gen`, `character_events_gen`) run in parallel, each using `events_model` (cheap/fast). They produce independent, potentially conflicting timelines representing what characters *planned* and what *reality* did. No file I/O occurs during fan-out.

7. `event_integration` (pure Python fan-in) collects all raw events, assembles a partial `StepTimeline` in `_current_step_raw_timeline`, and advances `current_year` and `step_index`.

8. `step_integration` — a ReAct agent using `integration_model` — reads the three disjoint fan-out timelines, finds where reality interrupted plans, and synthesises a coherent integrated narrative where characters react and adapt. It also honours pressure signals (spawning/killing characters), accepts or rejects lifecycle proposals, rewrites ERA sections, writes all character files, assembles the final `StepTimeline`, appends it to `step_timelines`, and flushes it to disk.

After `step_integration`, the `check_block_complete` conditional evaluates `step_index`. If more steps remain in the current block, control returns to `chance_events`. Otherwise, control proceeds to `timeline_merge`.

## 4.4. Phase 3 to Phase 4

When `step_index >= step_count`, the accumulated `step_timelines` contain `step_count` entries covering `step_size * step_count` years. Control flows to `timeline_merge` → `post_merger_review` → `final_consolidation` → `location_construction` sequentially.

## 4.5. Phase 4 to Phase 3

After `location_construction`, the `check_stop_year` conditional evaluates `current_year`. If `current_year < stop_year`, `step_index` is reset to `0`, `step_timelines` is cleared, `block_index` is incremented, and control returns to `chance_events` for the next block. Otherwise, the pipeline terminates.

# 5. Error Handling

## 5.1. Retry Wrapper

Every node wraps its LLM calls in a retry decorator governed by the config values from (!SpecLite, docs/specs/CONFIG.md, 6). On failure, the decorator waits `backoff_base_seconds * (2 ** attempt_index)` seconds before retrying. With defaults (base=8, retries=3), the delays are 8s, 16s, 32s.

Retries apply to: LLM API errors (timeouts, rate limits, server errors), malformed LLM responses (unparseable output), and SpecLite tool failures (file not found, cache corruption).

## 5.2. Failure Propagation

After all retries are exhausted, the pipeline raises `LoreLitePipelineError` and halts. All files written to `./docs/world/` prior to the failure are preserved. The `LoreLiteState` at the time of failure is serialized to `./docs/world/.pipeline_state.json` by the node wrappers after each successful node.

## 5.3. Pipeline Recovery

The pipeline supports resuming from failures via the `NodeTracker` middleware in `src/lorelite/recovery.py`.

### Tracking File

After each successful node, `NodeTracker` writes `docs/world/.run_tracking.json` containing:
- `run_id` — UUID for this run.
- `status` — `"running"` | `"failed"` | `"completed"`.
- `completed` — dict of `"{node}:y{year}:s{step}:b{block}"` execution keys → cached `partial_output` + `files` journal (created files and pre-append byte sizes).
- `in_flight` — dict of keys for nodes that started but did not complete (crash location).

### File Journal and Rollback

Every call to `write_world_doc` and `append_to_world_doc` is recorded in the active `NodeFileRecorder` via a `ContextVar`. On resume, `in_flight` nodes have their filesystem mutations rolled back: created files are deleted, appended files are truncated to their pre-append size.

### CLI Flags

- `lorelite --resume` — load the tracking file, roll back in-flight nodes, then run the graph. Completed nodes are fast-passed (their cached `partial_output` is returned without re-running). Only the crashed node and all subsequent nodes execute.
- `lorelite --fresh` — delete tracking and state files, start from scratch.
- `lorelite` (no flags) — if a `running` or `failed` tracking file exists, the pipeline exits with a message asking for `--resume` or `--fresh`.

### Fast-Pass Mechanism

On resume, completed nodes return their cached `partial_output` immediately without invoking agent code. Because the state schema is `StateGraph(LoreLiteState)` with per-key channels, each node's partial output updates only the keys it originally changed — loop-control fields (`current_year`, `step_index`) are never inadvertently reset by fast-passing other nodes.

The nodes `event_integration` and `event_allocation` are excluded from fast-passing (`_ALWAYS_RUN`) and always re-execute, since their outputs depend on the live accumulated state and re-running them is zero LLM cost.

# 6. LangGraph Design Constraints

This section captures hard-learned design rules. Violating these rules produces silent infinite loops that are extremely difficult to debug.

## 6.1. Use StateGraph(LoreLiteState), Never StateGraph(dict)

**Rule**: The graph MUST be initialized as `StateGraph(LoreLiteState)`, never `StateGraph(dict)`.

**Why**: `StateGraph(dict)` creates a single `__root__: LastValue` channel for the entire state dict. `StateGraph(LoreLiteState)` creates one `LastValue` channel per field. These two schemas behave very differently in a loop.

With `StateGraph(dict)`:
- The `__root__` channel holds the whole state as the last written value.
- Node wrapper functions must return the FULL merged state (otherwise later nodes lose prior fields).
- When conditional edge routing functions are annotated with `LoreLiteState` (e.g., `check_block_complete(state: LoreLiteState)`), LangGraph registers per-key channels for those fields alongside `__root__`.
- `_get_updates` writes every key from the node's return value to its corresponding channel. Since wrapper functions return the full dict (including `step_index=0` from the stale `__root__`), every node resets all loop-control channels back to their initial values.
- `event_integration` advances `step_index` to 1, then `chance_events` resets it back to 0 in the same super-step sequence. The loop never terminates.

With `StateGraph(LoreLiteState)`:
- Every field is its own channel, initialized from the initial state passed to `ainvoke`.
- Nodes return only the fields they changed; LangGraph accumulates the rest.
- Loop-control fields (`current_year`, `step_index`) are only written by `event_integration`. No other node touches them. They advance correctly across iterations.

## 6.2. Nodes Return Partial Output Only

**Rule**: Node functions (and their wrappers) MUST return only the fields they mutated. Do NOT merge the full state into the return value.

**Why**: With `StateGraph(LoreLiteState)`, returning a full state dict causes every channel to be overwritten with the values from the current node's input state. Any loop-control fields written by a PREVIOUS node in the same iteration are reset to whatever THIS node received as input — which may be from before those fields were advanced.

Correct pattern:
```python
async def my_node(state: LoreLiteState) -> dict:
    return {"only_the_field_i_changed": new_value}
```

Wrong pattern (causes loop reset):
```python
async def my_node(state: LoreLiteState) -> dict:
    result = compute()
    merged = dict(state)      # ← NEVER DO THIS
    merged.update(result)
    return merged             # ← overwrites ALL channels with stale values
```

The `_simple_wrap` helper in `graph.py` correctly persists `{**state, **result}` to `.pipeline_state.json` for crash recovery while returning only `result` to LangGraph.

## 6.3. Fan-Out Parallel Branches Are Safe With Per-Key Channels

**Rule**: Parallel graph branches (fan-out) are only safe when each branch writes to a unique channel key.

**Why**: `LastValue` channels raise `InvalidUpdateError` if two parallel branches write to the same channel in the same super-step. With `StateGraph(LoreLiteState)`, `natural_events_gen` returns `{"_gen_natural_events": [...]}` and `unnatural_events_gen` returns `{"_gen_unnatural_events": [...]}` — each writes a unique channel, no conflict.

If a wrapper returned the FULL state (all keys), each branch would attempt to write `current_year`, `step_index`, etc. simultaneously — raising `InvalidUpdateError`. This is solved by returning partial output only (rule 6.2).

## 6.4. Conditional Edge Routing Functions Must Use LoreLiteState Annotations

**Rule**: Routing functions for `add_conditional_edges` MUST have `state: LoreLiteState` type annotations.

**Why**: LangGraph reads these annotations to register `LoreLiteState` as an input schema, creating the per-key channels needed for correct state accumulation. Without this annotation, no per-key channels are created and the pipeline falls back to `__root__`-only semantics (see 6.1).
