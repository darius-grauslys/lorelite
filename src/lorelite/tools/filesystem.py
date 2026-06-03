"""
Filesystem operations for writing LoreLite world documents.

All functions are idempotent where possible and are called by pipeline nodes
after receiving agent output. Agents do NOT call these directly.

Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 2) — directory layout.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4) — location files.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3) — region files.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5) — species files.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 6) — character files.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7) — timeline files.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8.3) — overview sections.
Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2) — failure propagation.
Implements (!SpecLite, docs/specs/AGENTS.md, 2.3) — output recording.
Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2) — load_pipeline_state.
"""

import json
import os
import re
from pathlib import Path

from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lorelite.recovery import NodeFileRecorder

# Set by NodeTracker.wrap_sequential / wrap_parallel before each node runs.
# write_world_doc and append_to_world_doc notify this recorder when active
# so the tracker can roll back filesystem mutations if the node crashes.
_active_recorder: ContextVar["NodeFileRecorder | None"] = ContextVar(
    "_active_recorder", default=None
)


# ---------------------------------------------------------------------------
# Directory scaffolding
# ---------------------------------------------------------------------------

def ensure_world_dirs(project_root: str = ".") -> None:
    """Create all required directories under ``docs/world/``.

    Idempotent — uses ``os.makedirs(..., exist_ok=True)``.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 2).
    """
    root = Path(project_root)
    dirs = [
        "docs/world",
        "docs/world/locations/natural",
        "docs/world/locations/constructed",
        "docs/world/locations/regions",
        "docs/world/species",
        "docs/world/characters",
        "docs/world/history",
    ]
    for d in dirs:
        (root / d).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Core write operations
# ---------------------------------------------------------------------------

def write_world_doc(path: str, content: str, project_root: str = ".") -> str:
    """Write a SpecLite-compliant markdown document.

    Validates that *content* starts with ``# 1. Overview`` and that the
    overview section does not exceed 512 characters.

    Creates parent directories if needed. Returns the absolute path written.

    Raises:
        ValueError: If the overview heading is missing or too long.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8.3).
    """
    if not content.strip().startswith("# 1. Overview"):
        raise ValueError(
            "World document must start with '# 1. Overview' per WORLD_SCHEMA.md §8.3"
        )

    overview_length = _extract_overview_length(content)
    if overview_length > 512:
        raise ValueError(
            f"Overview section exceeds 512 characters ({overview_length})"
        )

    full = Path(project_root) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")
    abs_path = str(full.resolve())

    recorder = _active_recorder.get()
    if recorder is not None:
        recorder.record_create(abs_path)

    return abs_path


def append_to_world_doc(path: str, section_content: str, project_root: str = ".") -> None:
    """Append a new section to an existing world document.

    Used for adding era sections to species/character files during
    back-citation injection.

    Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5.2).
    """
    full = Path(project_root) / path
    if not full.exists():
        raise FileNotFoundError(f"Cannot append to missing file: {full}")

    pre_size = full.stat().st_size

    with full.open("a", encoding="utf-8") as fh:
        fh.write("\n")
        fh.write(section_content)
        if not section_content.endswith("\n"):
            fh.write("\n")

    recorder = _active_recorder.get()
    if recorder is not None:
        recorder.record_append(str(full.resolve()), pre_size)


def save_pipeline_state(state: dict, project_root: str = ".") -> str:
    """Serialize the pipeline state to ``docs/world/.pipeline_state.json``.

    Per PIPELINE.md §5.2, the state is preserved on failure to enable
    manual recovery or resume.

    Returns the absolute path written.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2).
    """
    full = Path(project_root) / "docs/world/.pipeline_state.json"
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return str(full.resolve())


def load_pipeline_state(project_root: str = ".") -> dict | None:
    """Load the pipeline state from ``docs/world/.pipeline_state.json``.

    Returns the deserialized state dict, or *None* if the file does not exist.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.2).
    """
    full = Path(project_root) / "docs/world/.pipeline_state.json"
    if not full.exists():
        return None
    return json.loads(full.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Filename / path helpers
# ---------------------------------------------------------------------------

def sanitize_filename(name: str) -> str:
    """Convert *name* into a valid filename.

    - Spaces become underscores.
    - Non-alphanumeric characters (except ``_`` and ``-``) are removed.
    - Leading/trailing underscores are stripped.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 2).
    """
    sanitized = name.replace(" ", "_")
    sanitized = re.sub(r"[^A-Za-z0-9_\-]", "", sanitized)
    sanitized = sanitized.strip("_")
    return sanitized


def planet_path() -> str:
    """Return the relative path for the planet file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 3).
    """
    return "docs/world/PLANET.md"


def natural_location_path(name: str) -> str:
    """Return the relative path for a natural location file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.1).
    """
    return f"docs/world/locations/natural/{sanitize_filename(name)}.md"


def region_path(name: str) -> str:
    """Return the relative path for a region file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3).
    """
    return f"docs/world/locations/regions/{sanitize_filename(name)}.md"


def validate_region_template_citations(content: str) -> list[str]:
    """Find docs/templates/regions/ citations in *content*.

    Returns a list of matched template filenames (e.g. ['LAND_MASS.md']).
    Used by write_region to enforce the exactly-one-template-citation rule.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.3).
    """
    found: list[str] = []
    for match in _CITATION_RE.finditer(content):
        file_path = match.group(1).strip()
        if file_path.startswith("docs/templates/regions/"):
            # Extract just the filename
            filename = file_path.split("/")[-1]
            found.append(filename)
    return found


def constructed_location_path(name: str) -> str:
    """Return the relative path for a constructed location file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.2).
    """
    return f"docs/world/locations/constructed/{sanitize_filename(name)}.md"


def species_init_path(species: str) -> str:
    """Return the relative path for a species INIT file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.1).
    """
    return f"docs/world/species/INIT_{sanitize_filename(species)}.md"


def species_path(species: str) -> str:
    """Return the relative path for an ongoing species file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 5.2).
    """
    return f"docs/world/species/{sanitize_filename(species)}.md"


def character_path(name: str) -> str:
    """Return the relative path for a character file.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 6.1).
    """
    return f"docs/world/characters/{sanitize_filename(name)}.md"


def timeline_path(year_start: int, year_end: int, stop_year: int = 2000) -> str:
    """Return the relative path for a merged timeline block.

    Padding width is 4 digits if *stop_year* < 10 000, otherwise 5 digits.
    Per WORLD_SCHEMA.md §7.1.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7.1).
    """
    width = 5 if stop_year >= 10000 else 4
    start_str = str(year_start).zfill(width)
    end_str = str(year_end).zfill(width)
    return f"docs/world/history/YEAR_{start_str}_{end_str}.md"


# ---------------------------------------------------------------------------
# Citation validation helper
# ---------------------------------------------------------------------------

_CITATION_RE = re.compile(
    r"\(!SpecLite,\s*([^,\)]+)(?:,\s*([^\)]*))?\s*\)"
)


def validate_citation_format(content: str) -> list[str]:
    """Find SpecLite citations in *content* and return warnings for malformed paths.

    A path is considered malformed if it does not start with ``docs/``.
    This is a soft check — warnings, not errors.

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8.2).
    """
    warnings: list[str] = []
    for match in _CITATION_RE.finditer(content):
        file_path = match.group(1).strip()
        if not file_path.startswith("docs/"):
            warnings.append(
                f"Malformed citation path (should start with 'docs/'): {file_path!r}"
            )
    return warnings


# ---------------------------------------------------------------------------
# Discovery helpers
# ---------------------------------------------------------------------------

def discover_existing_species(project_root: str = ".") -> dict[str, str]:
    """Scan ``docs/world/species/`` for existing ongoing species files.

    Returns a dict mapping species name (derived from filename) to the
    absolute path of the species file.  INIT_ files are ignored.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 4.2).
    """
    species_dir = Path(project_root) / "docs/world/species"
    if not species_dir.exists():
        return {}

    species_files: dict[str, str] = {}
    for entry in species_dir.iterdir():
        if not entry.is_file() or entry.suffix != ".md":
            continue
        name = entry.stem
        if name.startswith("INIT_"):
            continue
        # Convert filename back to display name: underscores → spaces
        display_name = name.replace("_", " ")
        species_files[display_name] = str(entry.resolve())

    return species_files


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _extract_overview_length(content: str) -> int:
    """Return the length of the overview section body (excluding the heading).

    Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 8.3).
    """
    # Strip the heading line first
    lines = content.splitlines()
    if not lines:
        return 0

    # The first line must be the heading; drop it.
    overview_lines: list[str] = []
    for i, line in enumerate(lines):
        if i == 0:
            # heading line — skip
            continue
        # Next top-level or sub-level heading terminates the overview
        if re.match(r"^#{1,6}\s", line):
            break
        overview_lines.append(line)

    overview_text = "\n".join(overview_lines).strip()
    return len(overview_text)
