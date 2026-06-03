from __future__ import annotations
"""
LoreLite LangGraph pipeline assembly.

Implements (!SpecLite, docs/specs/PIPELINE.md, 2) — graph topology.
Implements (!SpecLite, docs/specs/PIPELINE.md, 2.1) — node definitions.
Implements (!SpecLite, docs/specs/PIPELINE.md, 2.2) — edges.
Implements (!SpecLite, docs/specs/PIPELINE.md, 2.3) — conditional edges.
Implements (!SpecLite, docs/specs/PIPELINE.md, 4) — phase flow.
Implements (!SpecLite, docs/specs/AGENTS.md, 7.6) — step_integration node.
"""

from langgraph.graph import StateGraph, START, END

from lorelite.nodes import character_lifecycle
from lorelite.nodes import event_allocation
from lorelite.nodes import natural_events_gen
from lorelite.nodes import unnatural_events_gen
from lorelite.nodes import character_events_gen
from lorelite.nodes import event_integration
from lorelite.nodes import final_consolidation
from lorelite.nodes import location_adjacency
from lorelite.nodes import location_construction
from lorelite.nodes import location_gen
from lorelite.nodes import post_merger_review
from lorelite.nodes import region_adjacency
from lorelite.nodes import region_gen
from lorelite.nodes import seed_narrative
from lorelite.nodes import species_timeline
from lorelite.nodes import timeline_merge
from lorelite.nodes import chance_events
from lorelite.nodes import character_timeline_integration
from lorelite.nodes import planet_region_integration
from lorelite.nodes import step_integration
from lorelite.nodes import world_gen
from lorelite.state import LoreLiteState
from lorelite.tools.filesystem import save_pipeline_state

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lorelite.recovery import NodeTracker

_graph_logger = logging.getLogger(__name__)


def check_block_complete(state: LoreLiteState) -> str:
    """Route after step_integration: continue loop or begin merge.

    step_index was already incremented by event_integration, so comparing
    against step_count here is correct — each completed step advances the
    index before we decide whether to merge.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 2.3).
    """
    if state["step_index"] < state["config"]["step_count"]:
        return "chance_events"
    return "timeline_merge"


def check_stop_year(state: LoreLiteState) -> str:
    """Route after location_construction: next block or terminate.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 2.3).
    """
    if state["current_year"] < state["config"]["stop_year"]:
        return "chance_events"
    return END


async def _location_construction_node(state: LoreLiteState) -> dict:
    """Wrapper that invokes the Location Construction Agent and resets
    per-block accumulators so the next history block starts clean.

    Per (!SpecLite, docs/specs/PIPELINE.md, 4.5) step_index is reset to 0
    and step_timelines is cleared when control returns to character_lifecycle.
    """
    result = await location_construction.run(state)
    result["step_index"] = 0
    result["step_timelines"] = []
    return result


def _simple_wrap(node_func):
    """Wrap a node for crash-recovery persistence without state merging.

    With ``StateGraph(LoreLiteState)``, each node receives the full
    accumulated state assembled from individual per-key channels and
    returns only the fields it mutated.  LangGraph updates those channels
    automatically — no full-state merge is needed here.

    After every successful node, the full state is persisted to
    ``docs/world/.pipeline_state.json`` for crash recovery.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2).
    """
    async def _wrapped(state):
        result = await node_func(state)

        # Persist the merged state for crash recovery.
        try:
            save_pipeline_state({**state, **result})
        except Exception:
            _graph_logger.warning(
                "Failed to persist pipeline state after node %s",
                getattr(node_func, "__name__", "?"),
                exc_info=True,
            )

        return result

    return _wrapped



def build_graph(tracker: "NodeTracker | None" = None):
    """Assemble and compile the LoreLite StateGraph.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 2).

    Returns a CompiledGraph ready for ``ainvoke`` / ``invoke``.
    """
    # event_integration and event_allocation always re-run (never fast-passed).
    # They advance loop-control fields (current_year, step_index) from the
    # current live state — caching their outputs across loop iterations risks
    # stale step_timelines accumulation.  Both are pure Python with zero LLM cost.
    # step_integration has LLM calls and filesystem writes, so it IS fast-passable
    # during crash recovery — do NOT add it to _ALWAYS_RUN.
    _ALWAYS_RUN = {"event_integration", "event_allocation"}

    def _seq(name: str, fn):
        """Select sequential wrapper: NodeTracker if available, else _simple_wrap."""
        if tracker is not None and name not in _ALWAYS_RUN:
            return tracker.wrap_sequential(name, fn)
        return _simple_wrap(fn)

    def _par(name: str, fn):
        """Select parallel wrapper: NodeTracker if available, else bare function.

        With ``StateGraph(LoreLiteState)``, parallel nodes return their partial
        output and LangGraph accumulates per-key channels automatically.
        No wrapper is needed for the no-tracker path.
        """
        if tracker is not None:
            return tracker.wrap_parallel(name, fn)
        return fn

    graph = StateGraph(LoreLiteState)

    # --- Phase 1: world construction ---
    graph.add_node("world_gen", _seq("world_gen", world_gen.run))
    graph.add_node("region_gen", _seq("region_gen", region_gen.run))
    graph.add_node("planet_region_integration", _seq("planet_region_integration", planet_region_integration.run))
    graph.add_node("region_adjacency", _seq("region_adjacency", region_adjacency.run))
    graph.add_node("location_gen", _seq("location_gen", location_gen.run))
    graph.add_node("location_adjacency", _seq("location_adjacency", location_adjacency.run))
    graph.add_node("seed_narrative", _seq("seed_narrative", seed_narrative.run))

    # --- Phase 3 history loop ---
    graph.add_node("chance_events", _seq("chance_events", chance_events.run))
    graph.add_node("character_lifecycle", _seq("character_lifecycle", character_lifecycle.run))
    graph.add_node("character_timeline_integration", _seq("character_timeline_integration", character_timeline_integration.run))
    graph.add_node("species_timeline", _seq("species_timeline", species_timeline.run))
    graph.add_node("event_allocation", _seq("event_allocation", event_allocation.run))
    graph.add_node("natural_events_gen", _par("natural_events_gen", natural_events_gen.run))
    graph.add_node("unnatural_events_gen", _par("unnatural_events_gen", unnatural_events_gen.run))
    graph.add_node("character_events_gen", _par("character_events_gen", character_events_gen.run))
    graph.add_node("event_integration", _seq("event_integration", event_integration.run))
    graph.add_node("step_integration", _seq("step_integration", step_integration.run))

    # --- Phase 4 merge / consolidation ---
    graph.add_node("timeline_merge", _seq("timeline_merge", timeline_merge.run))
    graph.add_node("post_merger_review", _seq("post_merger_review", post_merger_review.run))
    graph.add_node("final_consolidation", _seq("final_consolidation", final_consolidation.run))
    graph.add_node("location_construction", _seq("location_construction", _location_construction_node))

    # --- Sequential edges ---
    graph.add_edge(START, "world_gen")
    graph.add_edge("world_gen", "region_gen")
    graph.add_edge("region_gen", "planet_region_integration")
    graph.add_edge("planet_region_integration", "region_adjacency")
    graph.add_edge("region_adjacency", "location_gen")
    graph.add_edge("location_gen", "location_adjacency")
    graph.add_edge("location_adjacency", "seed_narrative")
    graph.add_edge("seed_narrative", "chance_events")
    graph.add_edge("chance_events", "character_lifecycle")
    graph.add_edge("character_lifecycle", "character_timeline_integration")
    graph.add_edge("character_timeline_integration", "species_timeline")
    graph.add_edge("species_timeline", "event_allocation")
    graph.add_edge("event_allocation", "natural_events_gen")
    graph.add_edge("event_allocation", "unnatural_events_gen")
    graph.add_edge("event_allocation", "character_events_gen")
    graph.add_edge("natural_events_gen", "event_integration")
    graph.add_edge("unnatural_events_gen", "event_integration")
    graph.add_edge("character_events_gen", "event_integration")
    graph.add_edge("event_integration", "step_integration")
    graph.add_edge("timeline_merge", "post_merger_review")
    graph.add_edge("post_merger_review", "final_consolidation")
    graph.add_edge("final_consolidation", "location_construction")

    # --- Conditional edges ---
    # check_block_complete now routes from step_integration (was event_integration).
    # step_index is advanced by event_integration before step_integration runs,
    # so the comparison is correct when evaluated here.
    graph.add_conditional_edges("step_integration", check_block_complete)
    graph.add_conditional_edges("location_construction", check_stop_year)

    return graph.compile()
