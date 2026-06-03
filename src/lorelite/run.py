"""
LoreLite pipeline runner.

Implements (!SpecLite, docs/specs/LORELITE.md, 5) — quick start entry point.
Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2) — failure propagation and resume.
"""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from lorelite.config import load_config
from lorelite.graph import build_graph
from lorelite.recovery import NodeTracker
from lorelite.retry import LoreLitePipelineError
from lorelite.state import create_initial_state
from lorelite.tools.filesystem import (
    discover_existing_species,
    load_pipeline_state,
    save_pipeline_state,
)
from lorelite.tools.speclite import shutdown_speclite_client

logger = logging.getLogger(__name__)

_TRACKING_PATH = "docs/world/.run_tracking.json"
_STATE_PATH = "docs/world/.pipeline_state.json"


class _FlushingFileHandler(logging.FileHandler):
    """FileHandler that flushes to disk after every record.

    The default FileHandler buffers writes and only flushes on clean
    process exit.  A KeyboardInterrupt (or any other non-clean termination)
    skips that flush, leaving log.txt empty or truncated.  Flushing after
    every emit guarantees that every log line reaches disk immediately.
    """

    def emit(self, record: logging.LogRecord) -> None:  # type: ignore[override]
        super().emit(record)
        self.flush()


def _setup_logging() -> None:
    """Configure logging to stdout and to log.txt in the CWD (overwritten each run).

    Implements (!SpecLite, docs/specs/LORELITE.md, 5).
    """
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    root = logging.getLogger()
    root.setLevel(logging.INFO)

    # Clear any handlers added by a previous call (guards against double-init).
    root.handlers.clear()

    # Stdout handler — preserves existing console output behaviour.
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(fmt)
    root.addHandler(stdout_handler)

    # File handler — overwrite log.txt in CWD at the start of every run.
    # Uses _FlushingFileHandler so log.txt is written even on KeyboardInterrupt.
    file_handler = _FlushingFileHandler("log.txt", mode="w", encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)


async def run_pipeline(
    config_path: str | None = None,
    resume: bool = False,
    fresh: bool = False,
) -> dict:
    """Load configuration, build the graph, and execute the pipeline.

    On failure the run is marked as 'failed' in the tracking file and the
    exception is re-raised.  On success the tracking file is marked
    'completed'.

    Pass ``resume=True`` to continue a previous incomplete run.
    Pass ``fresh=True`` to discard all previous progress and start over.

    Returns the final LoreLiteState dict.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2).
    """
    _setup_logging()

    config = load_config(config_path)

    # ------------------------------------------------------------------
    # --fresh: wipe previous tracking and state
    # ------------------------------------------------------------------
    if fresh:
        for p in [_TRACKING_PATH, _STATE_PATH]:
            try:
                os.unlink(p)
                logger.info("Fresh run: removed %s", p)
            except FileNotFoundError:
                pass

    # ------------------------------------------------------------------
    # Detect incomplete run when no flag is given
    # ------------------------------------------------------------------
    tracking_exists = Path(_TRACKING_PATH).exists()

    if tracking_exists and not resume and not fresh:
        meta = NodeTracker.peek(_TRACKING_PATH)
        if meta.get("status") in ("running", "failed"):
            raise LoreLitePipelineError(
                f"An incomplete run was detected "
                f"(run_id: {meta.get('run_id')}, "
                f"last_updated: {meta.get('last_updated')}).\n"
                f"  Use --resume to continue from where it left off.\n"
                f"  Use --fresh  to discard previous progress and start over."
            )

    # ------------------------------------------------------------------
    # Initialise tracker and starting state
    # ------------------------------------------------------------------
    if resume and Path(_TRACKING_PATH).exists():
        meta = NodeTracker.peek(_TRACKING_PATH)
        logger.info(
            "Resuming run %s (last_updated: %s, completed nodes: to be loaded)",
            meta.get("run_id"),
            meta.get("last_updated"),
        )
        tracker = NodeTracker.load(_TRACKING_PATH)
        tracker.rollback_in_flight()
        # Reset status to running for this resume attempt
        tracker._data["status"] = "running"
        tracker._save()

        saved_state = load_pipeline_state()
        if saved_state is None:
            logger.warning(
                "No pipeline state file found for resume — starting from initial state"
            )
            initial_state = create_initial_state(config)
        else:
            initial_state = saved_state
            # Always use the freshly loaded config in case anything changed.
            initial_state["config"] = config
            logger.info(
                "Resumed from pipeline state (current_year=%d, step_index=%d)",
                initial_state.get("current_year", 0),
                initial_state.get("step_index", 0),
            )
    else:
        tracker = NodeTracker.fresh(_TRACKING_PATH)
        initial_state = create_initial_state(config)

        # Pre-flight: discover existing species so the pipeline can augment
        # a world that already has species defined.
        existing_species = discover_existing_species()
        if existing_species:
            initial_state["species_files"] = existing_species
            logger.info(
                "Pre-flight: discovered %d existing species — %s",
                len(existing_species),
                ", ".join(sorted(existing_species.keys())),
            )

    graph = build_graph(tracker=tracker)

    # Compute a recursion limit sufficient for the configured run length.
    # LangGraph counts "super-steps": one per sequential node, one per
    # parallel fan-out clique.  The inner history loop runs
    # (stop_year / step_size) iterations × ~10 nodes each; Phase 4 merge
    # adds ~5 nodes per block.  A 2× safety factor absorbs retries.
    _total_iters = max(1, config["stop_year"] // config["step_size"])
    _num_blocks  = max(1, _total_iters // config["step_count"])
    _recursion_limit = max(10_000, (_total_iters * 10 + _num_blocks * 5 + 20) * 2)

    logger.info(
        "Starting LoreLite pipeline (stop_year=%d, recursion_limit=%d)",
        config["stop_year"], _recursion_limit,
    )

    try:
        result = await graph.ainvoke(
            initial_state,
            config={"recursion_limit": _recursion_limit},
        )
    except LoreLitePipelineError:
        logger.exception("Pipeline failed.")
        tracker.mark_failed()
        raise
    except Exception:
        logger.exception("Unexpected pipeline failure.")
        tracker.mark_failed()
        raise
    finally:
        shutdown_speclite_client()

    tracker.mark_completed()
    logger.info("Pipeline completed successfully.")
    return result


def main() -> None:
    """CLI entry point for LoreLite.

    Implements (!SpecLite, docs/specs/LORELITE.md, 5).
    """
    load_dotenv()

    parser = argparse.ArgumentParser(
        prog="lorelite",
        description="LoreLite procedural world generation pipeline",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to configuration YAML/JSON file",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from a previous incomplete run",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Discard all previous progress and start over",
    )
    args = parser.parse_args()

    if args.resume and args.fresh:
        print("ERROR: --resume and --fresh are mutually exclusive.", file=sys.stderr)
        sys.exit(1)

    try:
        final_state = asyncio.run(
            run_pipeline(args.config, resume=args.resume, fresh=args.fresh)
        )
    except LoreLitePipelineError as exc:
        print(f"Pipeline failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        sys.exit(1)

    # Print summary
    species_count = len(final_state.get("species_files", {}))
    character_count = len(final_state.get("character_files", {}))
    block_count = len(final_state.get("completed_blocks", []))

    print("\n=== LoreLite Pipeline Summary ===")
    print(f"Species generated:      {species_count}")
    print(f"Characters generated:   {character_count}")
    print(f"Timeline blocks merged: {block_count}")
    print("=================================\n")
