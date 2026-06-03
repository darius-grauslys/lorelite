"""
Pipeline recovery middleware — node-level execution tracking and resume support.

NodeFileRecorder tracks filesystem mutations made during a single node
execution so they can be rolled back if the node crashes mid-run.

NodeTracker wraps every pipeline node, persisting execution state to
docs/world/.run_tracking.json so a failed run can be resumed with --resume.

On resume:
  • completed nodes are fast-passed (cached partial_output returned instantly)
  • in_flight nodes are rolled back (files deleted/truncated) then re-run
  • absent nodes run normally

Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2) — failure propagation and resume.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# NodeFileRecorder
# ---------------------------------------------------------------------------

class NodeFileRecorder:
    """Records every filesystem mutation made during one node execution.

    Populated automatically via the _active_recorder ContextVar in
    lorelite.tools.filesystem — nodes and agent tools do not need to call
    this directly.
    """

    def __init__(self) -> None:
        self.created_files: list[str] = []
        # Each entry: {"path": str, "pre_size": int}
        self.appended_files: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record_create(self, path: str) -> None:
        """Record that *path* was created by the active node."""
        self.created_files.append(path)

    def record_append(self, path: str, pre_size: int) -> None:
        """Record that *path* was appended to; *pre_size* is its byte-length before the append."""
        self.appended_files.append({"path": path, "pre_size": pre_size})

    # ------------------------------------------------------------------
    # Rollback
    # ------------------------------------------------------------------

    def rollback(self) -> None:
        """Undo all recorded filesystem mutations.

        - Created files are deleted.
        - Appended files are truncated back to their pre-append size.
        """
        for path in self.created_files:
            try:
                Path(path).unlink(missing_ok=True)
                logger.info("Rollback: deleted %s", path)
            except Exception as exc:
                logger.warning("Rollback: failed to delete %s: %s", path, exc)

        for entry in self.appended_files:
            fpath = entry["path"]
            pre_size = entry["pre_size"]
            try:
                p = Path(fpath)
                if p.exists():
                    with open(p, "r+b") as fh:
                        fh.truncate(pre_size)
                    logger.info("Rollback: truncated %s to %d bytes", fpath, pre_size)
            except Exception as exc:
                logger.warning("Rollback: failed to truncate %s: %s", fpath, exc)

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "created_files": list(self.created_files),
            "appended_files": list(self.appended_files),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NodeFileRecorder":
        recorder = cls()
        recorder.created_files = list(data.get("created_files", []))
        recorder.appended_files = list(data.get("appended_files", []))
        return recorder


# ---------------------------------------------------------------------------
# NodeTracker
# ---------------------------------------------------------------------------

class NodeTracker:
    """Middleware that wraps every pipeline node with execution tracking.

    Usage
    -----
    Fresh run::

        tracker = NodeTracker.fresh("docs/world/.run_tracking.json")
        graph = build_graph(tracker=tracker)

    Resume run::

        tracker = NodeTracker.load("docs/world/.run_tracking.json")
        tracker.rollback_in_flight()
        graph = build_graph(tracker=tracker)
    """

    def __init__(self, tracking_path: str, data: dict) -> None:
        self._tracking_path = tracking_path
        self._data = data

    # ------------------------------------------------------------------
    # Constructors
    # ------------------------------------------------------------------

    @classmethod
    def fresh(cls, tracking_path: str) -> "NodeTracker":
        """Create a new tracking file for a fresh run."""
        data: dict = {
            "run_id": str(uuid.uuid4()),
            "status": "running",
            "started_at": _now(),
            "last_updated": _now(),
            "completed": {},
            "in_flight": {},
        }
        tracker = cls(tracking_path, data)
        tracker._save()
        logger.info("NodeTracker: started fresh run %s", data["run_id"])
        return tracker

    @classmethod
    def load(cls, tracking_path: str) -> "NodeTracker":
        """Load an existing tracking file for resume."""
        path = Path(tracking_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        logger.info(
            "NodeTracker: loaded run %s (status: %s, completed nodes: %d)",
            data.get("run_id"),
            data.get("status"),
            len(data.get("completed", {})),
        )
        return cls(tracking_path, data)

    @classmethod
    def peek(cls, tracking_path: str) -> dict:
        """Return header metadata only — run_id, status, started_at, last_updated."""
        path = Path(tracking_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            "run_id": data.get("run_id"),
            "status": data.get("status"),
            "started_at": data.get("started_at"),
            "last_updated": data.get("last_updated"),
        }

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def rollback_in_flight(self) -> None:
        """Roll back filesystem mutations from crashed nodes and clear in_flight.

        Called once at the start of a --resume run before the graph executes.
        """
        in_flight = self._data.get("in_flight", {})
        if not in_flight:
            logger.info("NodeTracker: no in_flight entries to roll back")
            return

        for key, entry in list(in_flight.items()):
            node_name = entry.get("node", key.split(":")[0])
            logger.warning(
                "NodeTracker: rolling back in_flight node '%s' (key: %s)",
                node_name,
                key,
            )
            recorder = NodeFileRecorder.from_dict(entry.get("files", {}))
            recorder.rollback()

        self._data["in_flight"] = {}
        self._save()
        logger.info("NodeTracker: all in_flight entries cleared")

    def mark_completed(self) -> None:
        """Mark the run as successfully completed."""
        self._data["status"] = "completed"
        self._data["last_updated"] = _now()
        self._save()
        logger.info("NodeTracker: run %s marked as completed", self._data.get("run_id"))

    def mark_failed(self) -> None:
        """Mark the run as failed (allows --resume to detect it)."""
        self._data["status"] = "failed"
        self._data["last_updated"] = _now()
        self._save()
        logger.info("NodeTracker: run %s marked as failed", self._data.get("run_id"))

    # ------------------------------------------------------------------
    # Node wrappers
    # ------------------------------------------------------------------

    def wrap_sequential(self, node_name: str, node_func) -> Any:
        """Wrap a sequential node: fast-pass if completed, else track and run.

        Returns the full merged state dict (same contract as _wrap_node).
        """
        tracker = self

        async def _wrapped(state: dict) -> dict:
            # Import here to avoid circular imports at module load time.
            from lorelite.tools.filesystem import _active_recorder, save_pipeline_state

            key = _make_key(node_name, state)

            # --- Fast-pass ---
            completed = tracker._data.get("completed", {})
            if key in completed:
                partial = completed[key].get("partial_output") or {}
                logger.info(
                    "NodeTracker: fast-passing '%s' (key: %s, cached_fields: %s)",
                    node_name, key, list(partial.keys()),
                )
                return partial

            # --- Clear stale in_flight (should have been cleared by rollback_in_flight) ---
            in_flight = tracker._data.setdefault("in_flight", {})
            if key in in_flight:
                logger.warning(
                    "NodeTracker: '%s' still in_flight at execution — clearing and re-running",
                    node_name,
                )
                del in_flight[key]

            # --- Set up recorder ---
            recorder = NodeFileRecorder()
            token = _active_recorder.set(recorder)

            # --- Mark in_flight ---
            in_flight[key] = {
                "node": node_name,
                "started_at": _now(),
                "files": recorder.to_dict(),
            }
            tracker._data["last_updated"] = _now()
            tracker._save()

            result: dict = {}
            try:
                result = await node_func(state)
            except Exception:
                raise
            finally:
                _active_recorder.reset(token)
                # Always update the on-disk in_flight entry with the files
                # actually recorded before raising/completing.
                if key in tracker._data.get("in_flight", {}):
                    tracker._data["in_flight"][key]["files"] = recorder.to_dict()
                    tracker._data["last_updated"] = _now()
                    tracker._save()

            # --- Persist full state for crash recovery ---
            try:
                save_pipeline_state({**state, **result})
            except Exception:
                logger.warning(
                    "NodeTracker: failed to persist pipeline state after '%s'",
                    node_name,
                    exc_info=True,
                )

            # --- Move to completed ---
            tracker._data["in_flight"].pop(key, None)
            tracker._data.setdefault("completed", {})[key] = {
                "node": node_name,
                "completed_at": _now(),
                "partial_output": _safe_serialize(result),
                "files": recorder.to_dict(),
            }
            tracker._data["last_updated"] = _now()
            tracker._save()

            logger.debug("NodeTracker: completed '%s' (key: %s)", node_name, key)
            return result

        return _wrapped

    def wrap_parallel(self, node_name: str, node_func) -> Any:
        """Wrap a fan-out branch node: fast-pass if completed, else track and run.

        Returns ONLY partial output (not merged state) — required for parallel
        branches to avoid InvalidUpdateError.
        """
        tracker = self

        async def _wrapped(state: dict) -> dict:
            from lorelite.tools.filesystem import _active_recorder

            key = _make_key(node_name, state)

            # --- Fast-pass ---
            completed = tracker._data.get("completed", {})
            if key in completed:
                partial = completed[key].get("partial_output") or {}
                logger.info(
                    "NodeTracker: fast-passing parallel '%s' (key: %s, cached_fields: %s)",
                    node_name, key, list(partial.keys()),
                )
                return partial

            # --- Clear stale in_flight ---
            in_flight = tracker._data.setdefault("in_flight", {})
            if key in in_flight:
                logger.warning(
                    "NodeTracker: parallel '%s' still in_flight — clearing and re-running",
                    node_name,
                )
                del in_flight[key]

            # --- Set up recorder ---
            recorder = NodeFileRecorder()
            token = _active_recorder.set(recorder)

            # --- Mark in_flight ---
            in_flight[key] = {
                "node": node_name,
                "started_at": _now(),
                "files": recorder.to_dict(),
            }
            tracker._data["last_updated"] = _now()
            tracker._save()

            result: dict = {}
            try:
                result = await node_func(state)
            except Exception:
                raise
            finally:
                _active_recorder.reset(token)
                if key in tracker._data.get("in_flight", {}):
                    tracker._data["in_flight"][key]["files"] = recorder.to_dict()
                    tracker._data["last_updated"] = _now()
                    tracker._save()

            # --- Move to completed (no state merge for parallel nodes) ---
            tracker._data["in_flight"].pop(key, None)
            tracker._data.setdefault("completed", {})[key] = {
                "node": node_name,
                "completed_at": _now(),
                "partial_output": _safe_serialize(result),
                "files": recorder.to_dict(),
            }
            tracker._data["last_updated"] = _now()
            tracker._save()

            logger.debug("NodeTracker: completed parallel '%s' (key: %s)", node_name, key)
            return result

        return _wrapped

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _save(self) -> None:
        """Atomically persist tracking data (write .tmp then rename)."""
        path = Path(self._tracking_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, allow_nan=False), encoding="utf-8")
        tmp.replace(path)


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_key(node_name: str, state: dict) -> str:
    """Build a unique execution key for this node at this pipeline position."""
    y = state.get("current_year", 0)
    s = state.get("step_index", 0)
    b = state.get("block_index", 0)
    return f"{node_name}:y{y}:s{s}:b{b}"


def _safe_serialize(data: dict) -> dict:
    """Serialize *data* for caching in the tracking file.

    Tries the full dict first.  If any value is not JSON-serializable (e.g.
    float('nan'), numpy scalars, custom objects), falls back to a field-by-field
    pass that keeps every serializable key and drops the rest.

    Critically, primitive loop-control fields (step_index, current_year,
    block_index) are always plain ints and will always survive — so the
    history loop can never get stuck even if large accumulator fields like
    step_timelines contain problematic values.
    """
    try:
        json.dumps(data, allow_nan=False)
        return data
    except (TypeError, ValueError):
        pass

    # Field-by-field fallback
    safe: dict = {}
    dropped: list[str] = []
    for k, v in data.items():
        try:
            json.dumps(v, allow_nan=False)
            safe[k] = v
        except (TypeError, ValueError):
            dropped.append(k)

    if dropped:
        logger.warning(
            "NodeTracker: partial_output had non-serializable field(s) %s; "
            "those fields will not be fast-passed on resume (loop-control "
            "fields step_index/current_year are unaffected)",
            dropped,
        )
    return safe
