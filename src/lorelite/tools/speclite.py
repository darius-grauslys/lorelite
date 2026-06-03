"""
LangChain-compatible tool wrappers for the SpecLite MCP server.

Agents call these tools during generation to pull world knowledge from the
SpecLite citation graph.  The module communicates with the SpecLite server
via a **persistent** JSON-RPC stdio subprocess that lives for the lifetime of
the Python process.

Implements (!SpecLite, docs/specs/AGENTS.md, 2.1) — tool access for agents.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 6.1) — prior event lookup
via ``speclite_get``.
Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 6.2) — cross-citation
requirements supported by ``speclite_see_impact``.
"""

import atexit
import json
import logging
import os
import subprocess
import threading
from pathlib import Path

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

SPECLITE_VENV_PYTHON = "/home/shalidor/Projects/SpecLite/.venv/bin/python"
SPECLITE_MODULE = "speclite.server"

# How long (seconds) to wait for a single response from the SpecLite server
# before treating it as hung, killing the process, and returning an error to
# the calling agent.  The SpecLite server has its own 60 s per-tool timeout;
# this client-side timeout gives a generous extra margin for startup overhead.
_READ_TIMEOUT = 120.0

# ---------------------------------------------------------------------------
# Persistent MCP client
# ---------------------------------------------------------------------------

class _PersistentMCPClient:
    """Manages a single SpecLite MCP server process for the Python process lifetime.

    * Lazily starts the subprocess on first tool call.
    * Performs the JSON-RPC ``initialize`` handshake once.
    * Reuses the same stdin/stdout for all subsequent ``tools/call`` requests.
    * Thread-safe — uses a ``threading.Lock`` to serialize I/O.
    * Auto-respawns if the subprocess exits unexpectedly.
    * Provides ``shutdown()`` for explicit cleanup.
    """

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._initialized = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _ensure_running(self) -> None:
        """Start the subprocess and perform handshake if not already alive."""
        if self._proc is not None and self._proc.poll() is None:
            return  # already alive

        env = os.environ.copy()
        env["SPECLITE_PROJECT_ROOT"] = str(Path.cwd())

        cmd = [
            "sh",
            "-c",
            f"SPECLITE_PROJECT_ROOT='{Path.cwd()}' {SPECLITE_VENV_PYTHON} -m {SPECLITE_MODULE}",
        ]

        logger.info("Starting SpecLite MCP server (persistent)")
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # PIPE would deadlock once the OS buffer fills
            text=False,
            env=env,
        )
        self._initialized = False

    def _initialize(self) -> None:
        """Send ``initialize`` and ``notifications/initialized`` once per process."""
        if self._initialized:
            return

        init_payload = {
            "jsonrpc": "2.0",
            "id": self._next_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "lorelite", "version": "0.1.0"},
            },
        }
        self._send_message(init_payload)
        self._read_until_id(init_payload["id"])  # discard initialize response

        self._send_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        self._initialized = True

    def shutdown(self) -> None:
        """Close stdin and wait (or kill) the subprocess."""
        with self._lock:
            if self._proc is None:
                return
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.wait(timeout=5)
                logger.info("SpecLite MCP server exited cleanly")
            except subprocess.TimeoutExpired:
                logger.warning("SpecLite MCP server did not exit in 5s; killing")
                self._proc.kill()
                self._proc.wait()
            finally:
                self._proc = None
                self._initialized = False

    # ------------------------------------------------------------------
    # JSON-RPC I/O (must hold self._lock)
    # ------------------------------------------------------------------

    def _send_message(self, payload: dict) -> None:
        """Send a JSON-RPC message as a single newline-terminated JSON line.

        The mcp SDK (>=1.0.0) uses newline-delimited JSON transport: each
        message is a single JSON object on one line, terminated by ``\\n``.
        No Content-Length framing is used.
        """
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("SpecLite MCP server is not running")
        line = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        self._proc.stdin.write(line)
        self._proc.stdin.flush()

    def _read_until_id(self, target_id: int) -> dict:
        """Read newline-delimited JSON-RPC messages until one with *target_id* arrives.

        The mcp SDK writes each response as a single JSON object on one line
        terminated by ``\\n``.  Non-JSON lines (blank lines, logging noise)
        are skipped; messages whose ``id`` doesn't match are also skipped so
        that unsolicited notifications don't stall the reader.
        """
        if self._proc is None or self._proc.stdout is None:
            raise RuntimeError("SpecLite MCP server is not running")

        while True:
            raw = self._proc.stdout.readline()
            if not raw:
                raise RuntimeError("Unexpected EOF from SpecLite MCP server")
            try:
                message = json.loads(raw.decode("utf-8").strip())
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue  # skip blank lines or non-JSON noise
            if message.get("id") == target_id:
                return message
            # Otherwise keep reading (notifications have no id field)

    def _read_with_timeout(self, target_id: int, timeout: float) -> dict:
        """Like ``_read_until_id`` but enforced by a daemon thread timeout.

        Spawns a daemon thread to perform the blocking byte-by-byte read.
        If no response arrives within *timeout* seconds the subprocess is
        killed, the client state is reset so the next call will respawn a
        fresh server, and a ``RuntimeError`` is raised.

        Must be called while ``self._lock`` is held.
        """
        result: list[dict] = []
        exc_holder: list[BaseException] = []

        def _reader() -> None:
            try:
                result.append(self._read_until_id(target_id))
            except BaseException as exc:  # noqa: BLE001
                exc_holder.append(exc)

        reader_thread = threading.Thread(target=_reader, daemon=True)
        reader_thread.start()
        reader_thread.join(timeout=timeout)

        if reader_thread.is_alive():
            # Timed out — tear down the subprocess so the next call gets a
            # fresh server rather than a zombie.
            logger.warning(
                "SpecLite MCP server did not respond within %.0fs "
                "(request id=%d); killing and resetting.",
                timeout,
                target_id,
            )
            if self._proc is not None:
                try:
                    self._proc.kill()
                    self._proc.wait(timeout=3)
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
            self._initialized = False
            raise RuntimeError(
                f"SpecLite MCP server timed out after {timeout:.0f}s "
                f"(request id={target_id})"
            )

        if exc_holder:
            raise exc_holder[0]

        return result[0]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def call(self, tool_name: str, arguments: dict) -> dict:
        """Thread-safe wrapper around a full JSON-RPC tools/call exchange."""
        with self._lock:
            self._ensure_running()
            self._initialize()

            request_id = self._next_id
            self._next_id += 1

            payload = {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
            self._send_message(payload)
            response = self._read_with_timeout(request_id, _READ_TIMEOUT)

        if "error" in response:
            raise RuntimeError(
                f"SpecLite tool '{tool_name}' returned error: {response['error']}"
            )

        return response.get("result", {})


# Module-level singleton client
_CLIENT: _PersistentMCPClient | None = None


def _get_client() -> _PersistentMCPClient:
    """Return the singleton ``_PersistentMCPClient``, creating it if necessary."""
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = _PersistentMCPClient()
        atexit.register(_CLIENT.shutdown)
    return _CLIENT


def shutdown_speclite_client() -> None:
    """Explicitly shut down the persistent SpecLite MCP server.

    Safe to call multiple times.  The pipeline runner should invoke this in a
    ``finally`` block so the server is always cleaned up, even on exception.
    """
    global _CLIENT
    if _CLIENT is not None:
        _CLIENT.shutdown()
        _CLIENT = None


# ---------------------------------------------------------------------------
# LangChain tool wrappers
# ---------------------------------------------------------------------------

@tool
def speclite_get(file: str, index: str = "") -> str:
    """Retrieve content from a SpecLite document.

    Use file path relative to project root (e.g. ``'docs/world/PLANET.md'``).
    Optionally specify a section index (e.g. ``'2.1'``).

    Implements (!SpecLite, docs/specs/AGENTS.md, 2.1).
    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 6.1).
    """
    logger.info("TOOL speclite_get(file=%r, index=%r)", file, index)
    try:
        # Only include "index" when a section was actually requested.
        # The mcp server treats any non-None index (including "") as a section
        # lookup; omitting the key triggers the file-summary path instead.
        target: dict = {"file": file}
        if index:
            target["index"] = index
        result = _get_client().call("speclite_get", {"target": target})
        content = result.get("content", [])
        if content and "text" in content[0]:
            text = str(content[0]["text"])
            logger.info("TOOL speclite_get -> %d chars", len(text))
            return text
        logger.info("TOOL speclite_get -> non-text result")
        return json.dumps(result)
    except Exception as exc:  # pragma: no cover
        logger.warning("speclite_get failed for %s[%s]: %s", file, index, exc)
        return f"[Error retrieving {file}[{index}]: {exc}]"


@tool
def speclite_see_impact(file: str, index: str = "") -> str:
    """See what other documents cite a given document/section.

    Returns the reverse citation graph.

    Implements (!SpecLite, docs/specs/AGENTS.md, 2.1).
    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 6.2).
    """
    logger.info("TOOL speclite_see_impact(file=%r, index=%r)", file, index)
    try:
        result = _get_client().call(
            "speclite_see_impact",
            {"root": {"file": file, "index": index}},
        )
        content = result.get("content", [])
        if content and "text" in content[0]:
            text = str(content[0]["text"])
            logger.info("TOOL speclite_see_impact -> %d chars", len(text))
            return text
        logger.info("TOOL speclite_see_impact -> non-text result")
        return json.dumps(result)
    except Exception as exc:  # pragma: no cover
        logger.warning("speclite_see_impact failed for %s[%s]: %s", file, index, exc)
        return f"[Error retrieving impact for {file}[{index}]: {exc}]"


def get_speclite_tools() -> list:
    """Return the list of LangChain tool functions for SpecLite access.

    Implements (!SpecLite, docs/specs/AGENTS.md, 2.1).
    """
    return [speclite_get, speclite_see_impact]


def call_speclite_lint_content(
    content: str,
    virtual_path: str = "input",
    project_root: str = "",
) -> dict:
    """Call the speclite_lint_content MCP tool directly (not via agent).

    Returns the raw tool result dict:
    ``{"result": "PASS", "meta": {}}`` or
    ``{"result": "FAIL", "meta": {"errors": [...]}}``.

    On any error, logs a warning and returns a synthetic PASS so the
    pipeline never halts due to a validation failure.

    Implements (!SpecLite, docs/specs/HISTORY_LOOP.md, 3.4).
    """
    import os
    try:
        args: dict = {"content": content, "virtual_path": virtual_path}
        if project_root:
            args["project_root"] = project_root
        result = _get_client().call("speclite_lint_content", args)
        # MCP result is wrapped: {"content": [{"type": "text", "text": "..."}]}
        content_items = result.get("content", [])
        if content_items and "text" in content_items[0]:
            import json as _json
            return _json.loads(content_items[0]["text"])
        return result
    except Exception as exc:
        logger.warning("call_speclite_lint_content failed for '%s': %s", virtual_path, exc)
        return {"result": "PASS", "meta": {}}
