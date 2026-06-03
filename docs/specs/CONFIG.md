# 1. Overview

Configuration schema for the LoreLite pipeline. Defines all tunable parameters including pipeline timing, world generation limits, LLM settings, and error handling policy. All settings have sensible defaults; a minimal config need only specify the LLM model identifier.

# 2. Configuration File

## 2.1. File Location and Format

The configuration file is located at the project root as `lorelite.yaml` (preferred) or `lorelite.json`. YAML format is recommended for readability. The pipeline loads configuration at startup and embeds it in the pipeline state as defined in (!SpecLite, docs/specs/PIPELINE.md, 3.1).

If no configuration file is found, the pipeline runs with all defaults listed in (!SpecLite, docs/specs/CONFIG.md, 7).

# 3. Pipeline Settings

These settings control the history loop timing and termination. They directly govern the loop behavior described in (!SpecLite, docs/specs/HISTORY_LOOP.md, 2).

## 3.1. stop_year

The year at which the history loop terminates. The pipeline generates history from year 0 through this value (exclusive). Once `current_year >= stop_year`, the pipeline exits the history loop, performs a final merge, and halts.

- **Type**: `int`
- **Default**: `2000`
- **Constraints**: Must be positive. Must be a multiple of `step_size * step_count` for clean block boundaries. If not a multiple, the final block is truncated.

## 3.2. step_size

Number of years covered by a single history loop iteration. Each iteration of the loop described in (!SpecLite, docs/specs/HISTORY_LOOP.md) processes exactly this many years of narrative.

- **Type**: `int`
- **Default**: `10`
- **Constraints**: Must be positive.

## 3.3. step_count

Number of history loop iterations accumulated before triggering a timeline merge. The merge process described in (!SpecLite, docs/specs/TIMELINE_MERGE.md) fires every `step_count` iterations. Each output timeline file covers `step_size * step_count` years.

- **Type**: `int`
- **Default**: `10`
- **Constraints**: Must be positive.

# 4. World Generation Settings

Settings for Phase 1 world generation as described in (!SpecLite, docs/specs/WORLD_GEN.md).

## 4.1. max_locations

Maximum number of natural location files to generate in `./docs/world/locations/natural/`. The World Architect Agent (see (!SpecLite, docs/specs/AGENTS.md, 3)) decides how many locations to create up to this cap based on the planet's geography.

- **Type**: `int`
- **Default**: `256`
- **Constraints**: Must be positive. Values above 512 are not recommended due to context window limits during later phases.

## 4.2. cosmology_prompt

Optional free-text prompt that guides the World Architect Agent's cosmology decisions. When provided, this string is injected into the world generation prompt to steer the flavor of world creation (e.g., "a world where magic is a fundamental force like gravity" or "hard science fiction with no supernatural elements").

- **Type**: `str`
- **Default**: `""` (empty — agent decides freely)

## 4.3. num_regions

Target number of regions to generate during Phase 1.2. The World Architect Agent (Region Phase) aims to produce this many regions, using all available templates under `docs/templates/regions/` at least once.

- **Type**: `int`
- **Default**: `6`
- **Constraints**: Must be positive. The agent may produce slightly fewer if the planet geography makes more regions implausible, but must use all templates at least once.

# 5. LLM Settings

## 5.1. model

The LLM model identifier passed to the LangChain model constructor. Must be compatible with the installed LangChain provider package.

- **Type**: `str`
- **Default**: None (required if no environment default)
- **Examples**: `"openai/gpt-4o"`, `"anthropic/claude-sonnet-4-20250514"`, `"openrouter/meta-llama/llama-3-70b"`

## 5.2. base_url

Optional base URL for an OpenAI-compatible API endpoint. When set, the pipeline routes all LLM calls to this URL instead of the default OpenAI API. This enables use with OpenRouter, Ollama, local inference servers, or any other OpenAI-compatible provider.

- **Type**: `str`
- **Default**: `""` (empty — uses the model's default endpoint)
- **Examples**: `"https://openrouter.ai/api/v1"`, `"http://localhost:11434/v1"`
- **Env var override**: `LORELITE_BASE_URL` (not yet implemented; use config file for now)

## 5.3. api_key

The API key for the LLM provider. This value is **not** stored in the config file; it is read from environment variables at runtime to prevent credential leakage.

- **Resolution order**:
  1. `LORELITE_API_KEY` environment variable
  2. `OPENAI_API_KEY` environment variable (fallback)
- **Best practice**: Set the key in a `.env` file in the project root. `python-dotenv` loads it automatically on startup.

## 5.4. temperature

Sampling temperature for LLM calls. Higher values produce more creative but less predictable output. The temperature value is shared across all agents but can be tuned per-agent via the model-specific LLM factories.

- **Type**: `float`
- **Default**: `0.7`
- **Constraints**: Must be in range `[0.0, 2.0]`.

## 5.5. events_model

Optional model identifier for the fan-out event generators (Phase 3.3b–3.3d — natural, unnatural, and character events). These nodes spawn many parallel ReAct agents per step, so a cheap and fast model is strongly recommended here.

- **Type**: `str`
- **Default**: `""` (falls back to `model` if empty)
- **Examples**: `"qwen/qwen3.6-flash"`, `"openai/gpt-4o-mini"`
- **Used by**: `natural_events_gen`, `unnatural_events_gen`, `character_events_gen`

## 5.6. integration_model

Optional model identifier for the per-step integration agent (Phase 3.3f). This agent reconciles the three disjoint fan-out timelines, synthesises the planned-vs-reality narrative, creates and kills characters, and writes all character files. A more capable model is recommended here.

- **Type**: `str`
- **Default**: `""` (falls back to `model` if empty)
- **Examples**: `"anthropic/claude-sonnet-4-20250514"`, `"openai/gpt-4o"`
- **Used by**: `step_integration`

# 6. Error Handling

Error handling policy applied uniformly to all LLM calls across all agents. See (!SpecLite, docs/specs/PIPELINE.md, 5) for how this integrates with the graph execution.

## 6.1. max_retries

Maximum number of retry attempts after an LLM call failure (timeout, rate limit, malformed response, etc.). The pipeline attempts the call once, then retries up to this count.

- **Type**: `int`
- **Default**: `3`

## 6.2. backoff_base_seconds

Base delay in seconds for exponential backoff between retries. Retry delays are: `base`, `base * 2`, `base * 4`, etc.

- **Type**: `int`
- **Default**: `8`
- **Computed delays** (with default): 8s, 16s, 32s.

## 6.3. failure_behavior

What happens after all retries are exhausted. In MVP, only `"halt"` is supported — the pipeline raises an exception and terminates, preserving all state written to the filesystem up to the point of failure.

- **Type**: `str`
- **Default**: `"halt"`
- **Valid values**: `"halt"`

# 8. Chance Multipliers

Per-category multipliers that control the probabilistic generation of world events, notable character creation, and character death. Each accumulator grows by its multiplier every time step. When an accumulator crosses 1.01, a percent check fires (chance = accumulator − 1.0). On failure the accumulator is squared, creating escalating pressure that makes the event increasingly likely over time. On success the accumulator resets to the multiplier value (one tick embedded).

See (!SpecLite, docs/specs/HISTORY_LOOP.md, 2.4) for the full accumulator algorithm.

## 8.1. notable_character_creation

Multiplier for generating new notable characters via the chance system.

- **Type**: `float`
- **Default**: `1.01`

## 8.2. natural_disaster_location

Multiplier for location-scale natural disasters (earthquakes, floods, etc.).

- **Type**: `float`
- **Default**: `1.01`

## 8.3. natural_disaster_region

Multiplier for region-scale natural disasters affecting multiple locations.

- **Type**: `float`
- **Default**: `1.005`

## 8.4. natural_disaster_world

Multiplier for world-scale natural catastrophes. Extremely rare.

- **Type**: `float`
- **Default**: `1.00000001`

## 8.5. supernatural_disaster_location

Multiplier for location-scale supernatural events (mana surges, divine interventions, etc.).

- **Type**: `float`
- **Default**: `1.008`

## 8.6. supernatural_disaster_region

Multiplier for region-scale supernatural events.

- **Type**: `float`
- **Default**: `1.003`

## 8.7. supernatural_disaster_world

Multiplier for world-scale supernatural catastrophes. Extremely rare.

- **Type**: `float`
- **Default**: `1.00000001`

## 8.8. character_death_natural

Multiplier for probabilistic character death by natural causes (old age, disease, accident).

- **Type**: `float`
- **Default**: `1.01`

## 8.9. character_death_unnatural

Multiplier for probabilistic character death by unnatural causes (assassination, magic, divine).

- **Type**: `float`
- **Default**: `1.005`

# 7. Default Values Summary

| Setting | Default | Section |
|---------|---------|---------|
| `stop_year` | `2000` | (!SpecLite, docs/specs/CONFIG.md, 3.1) |
| `step_size` | `10` | (!SpecLite, docs/specs/CONFIG.md, 3.2) |
| `step_count` | `10` | (!SpecLite, docs/specs/CONFIG.md, 3.3) |
| `max_locations` | `256` | (!SpecLite, docs/specs/CONFIG.md, 4.1) |
| `cosmology_prompt` | `""` | (!SpecLite, docs/specs/CONFIG.md, 4.2) |
| `num_regions` | `6` | (!SpecLite, docs/specs/CONFIG.md, 4.3) |
| `model` | (required) | (!SpecLite, docs/specs/CONFIG.md, 5.1) |
| `base_url` | `""` | (!SpecLite, docs/specs/CONFIG.md, 5.2) |
| `api_key` | (from env) | (!SpecLite, docs/specs/CONFIG.md, 5.3) |
| `temperature` | `0.7` | (!SpecLite, docs/specs/CONFIG.md, 5.4) |
| `events_model` | `""` (→ model) | (!SpecLite, docs/specs/CONFIG.md, 5.5) |
| `integration_model` | `""` (→ model) | (!SpecLite, docs/specs/CONFIG.md, 5.6) |
| `max_retries` | `3` | (!SpecLite, docs/specs/CONFIG.md, 6.1) |
| `backoff_base_seconds` | `8` | (!SpecLite, docs/specs/CONFIG.md, 6.2) |
| `failure_behavior` | `"halt"` | (!SpecLite, docs/specs/CONFIG.md, 6.3) |
| `chance_multipliers.notable_character_creation` | `1.01` | (!SpecLite, docs/specs/CONFIG.md, 8.1) |
| `chance_multipliers.natural_disaster_location` | `1.01` | (!SpecLite, docs/specs/CONFIG.md, 8.2) |
| `chance_multipliers.natural_disaster_region` | `1.005` | (!SpecLite, docs/specs/CONFIG.md, 8.3) |
| `chance_multipliers.natural_disaster_world` | `1.00000001` | (!SpecLite, docs/specs/CONFIG.md, 8.4) |
| `chance_multipliers.supernatural_disaster_location` | `1.008` | (!SpecLite, docs/specs/CONFIG.md, 8.5) |
| `chance_multipliers.supernatural_disaster_region` | `1.003` | (!SpecLite, docs/specs/CONFIG.md, 8.6) |
| `chance_multipliers.supernatural_disaster_world` | `1.00000001` | (!SpecLite, docs/specs/CONFIG.md, 8.7) |
| `chance_multipliers.character_death_natural` | `1.01` | (!SpecLite, docs/specs/CONFIG.md, 8.8) |
| `chance_multipliers.character_death_unnatural` | `1.005` | (!SpecLite, docs/specs/CONFIG.md, 8.9) |
