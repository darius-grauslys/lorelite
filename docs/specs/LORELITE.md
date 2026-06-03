# 1. Overview

LoreLite is a LangGraph agent pipeline for procedural world generation. It leverages SpecLite for document tracking across a cross-referenced world knowledge base in ./docs/world/. Agents use SpecLite tools to build context from prior events and produce narrative output recorded by the pipeline across four phases: world generation, seed narrative, history loop, and timeline merge.

# 2. Project Purpose

LoreLite generates coherent fictional worlds by orchestrating specialized LLM agents through a structured pipeline. Each agent reads prior world state via SpecLite citations, produces narrative content, and writes SpecLite-compliant markdown files. The result is a fully cross-referenced world knowledge base where every species, character, location, and historical event is traceable through bidirectional citation links.

The pipeline supports arbitrary cosmology types — scientific, magical, divine, or otherwise — and generates history from year zero through a configurable stop year (default 2,000). It produces detailed timelines with per-species and per-character subsections, and detects constructed locations from the narrative.

# 3. Spec File Index

The following specification files define LoreLite's behavior:

- (!SpecLite, docs/specs/CONFIG.md) — Configuration schema, default values, error handling policy.
- (!SpecLite, docs/specs/PIPELINE.md) — LangGraph graph topology, concrete state schema, phase flow, and error handling.
- (!SpecLite, docs/specs/AGENTS.md) — Agent role definitions, tool access contracts, and prompt patterns.
- (!SpecLite, docs/specs/WORLD_GEN.md) — Phase 1: world formation, planet definition, and natural location generation.
- (!SpecLite, docs/specs/SEED_NARRATIVE.md) — Phase 2: mortal race origins, year zero canon, and initial populations.
- (!SpecLite, docs/specs/HISTORY_LOOP.md) — Phase 3: history loop with character lifecycle, species timelines, and events.
- (!SpecLite, docs/specs/TIMELINE_MERGE.md) — Phase 4: timeline merging, post-merger review, consolidation, and constructed location detection.
- (!SpecLite, docs/specs/WORLD_SCHEMA.md) — World document directory layout and file format contracts for all generated files.

# 4. Technology Stack

- **Pipeline Framework**: LangGraph (Python) — defines the directed graph of agent nodes, edges, and conditional routing.
- **Document Tracking**: SpecLite (MCP tool) — provides `speclite_get` for content retrieval, `speclite_see_impact` for reverse citation tracing, and `speclite_lint` for compliance verification.
- **LLM Provider**: Configurable per (!SpecLite, docs/specs/CONFIG.md, 5). Any LangChain-compatible model.
- **Output Format**: SpecLite-compliant Markdown in `./docs/world/`. All generated documents follow the conventions defined in (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8).
- **Configuration**: YAML or JSON file. Schema defined in (!SpecLite, docs/specs/CONFIG.md, 2).

# 5. Quick Start

1. Install dependencies: `pip install -e ".[dev]"`
2. Copy `lorelite.example.yaml` to `lorelite.yaml` and configure LLM settings.
3. Optionally set `cosmology_prompt` to guide world flavor (see (!SpecLite, docs/specs/CONFIG.md, 4.2)).
4. Run: `python -m lorelite.run`
5. Generated world appears in `./docs/world/` with full SpecLite citation graph.
6. Verify documents: run `speclite_lint` against `docs/world/`.
