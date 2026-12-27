"""The runs of the working folder, summarised for the list screen (read only)."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from ..core import run_state as rs
from ..core.run_lock import is_locked
from ..core.scene_picture import shown_image
from .auto_view import list_label
from .costs_report import run_total

_RUN_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")


class StepSummary(BaseModel):
    status: str = "pending"
    updated_at: str | None = None
    detail: str | None = None
    error: str | None = None


class PublicationSummary(BaseModel):
    platform: str
    at: str = ""
    url: str = ""
    status: str = ""
    method: str = ""


class RunSummary(BaseModel):
    """One line of the run list."""

    #: Folder name, used as the run's identifier in the API.
    id: str
    topic: str = ""
    created_at: str | None = None
    title: str | None = None
    steps: dict[str, StepSummary] = Field(default_factory=dict)
    #: First key frame, relative to the run folder (None if not drawn yet).
    thumbnail: str | None = None
    has_final: bool = False
    published: list[PublicationSummary] = Field(default_factory=list)
    #: A task is working on this run right now (``run.lock`` held).
    locked: bool = False
    #: Sum of the recorded API calls of this run (USD), None when nothing was recorded.
    cost_usd: float | None = None
    #: « Non relue » or a stopped all-in-one run (#528).
    auto_label: str | None = None
    #: Why the run could not be read, if it could not.
    error: str | None = None


def valid_run_name(name: str) -> bool:
    """A run identifier is a plain folder name: no separator, no ``..``."""
    return bool(name) and name not in (".", "..") and set(name) <= _RUN_NAME_CHARS


def run_folder(output_dir: Path, name: str) -> Path | None:
    """The folder of run ``name`` inside ``output_dir``, or None if it is not a run."""
    if not valid_run_name(name):
        return None
    folder = output_dir / name
    return folder if (folder / rs.MANIFEST).is_file() else None


def summarise(run_dir: Path) -> RunSummary:

    summary = RunSummary(
        id=run_dir.name,
        locked=is_locked(run_dir),
        has_final=(run_dir / rs.FINAL).exists(),
        cost_usd=run_total(run_dir),
        auto_label=list_label(run_dir),
    )
    try:
        state = rs.RunState.load(run_dir)
    except (OSError, ValueError) as e:
        summary.error = f"manifest.json illisible : {e}"
        return summary
    summary.topic = state.topic
    summary.created_at = state.created_at
    summary.steps = {name: StepSummary(**record.model_dump()) for name, record in state.steps.items()}
    summary.published = [PublicationSummary(**p.model_dump()) for p in state.published.values()]
    try:
        script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        title = script.get("title") if isinstance(script, dict) else None
        summary.title = str(title) if title else None
    except (OSError, ValueError):
        pass
    first = shown_image(run_dir / rs.VISUALS_DIR, 0)
    if first is not None:
        summary.thumbnail = first.relative_to(run_dir).as_posix()
    return summary


def list_runs(output_dir: Path) -> list[RunSummary]:
    """Every run of ``output_dir``, most recent first; an unreadable run is listed with its error."""
    if not output_dir.is_dir():
        return []
    runs = [summarise(folder) for folder in output_dir.iterdir() if (folder / rs.MANIFEST).is_file()]
    return sorted(runs, key=lambda run: (run.created_at or "", run.id), reverse=True)
