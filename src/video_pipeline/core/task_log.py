"""The tasks of a video, kept after the app is closed: ``<run>/tasks.jsonl`` (#264).

Only the last :data:`KEPT` tasks; a task killed with the app never ends, so it has no line.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .files import write_text_atomic

__all__ = ["KEPT", "TASKS", "append", "read"]

TASKS = "tasks.jsonl"
KEPT = 50


def read(run_dir: Path) -> list[dict[str, Any]]:
    """Oldest first; an unreadable line is skipped."""
    try:
        lines = (run_dir / TASKS).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    found: list[dict[str, Any]] = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


def append(run_dir: Path, record: dict[str, Any]) -> None:
    """Add one task; rewritten atomically to keep the last :data:`KEPT`.

    Raises:
        OSError: when the file cannot be written.
    """
    records = [*read(run_dir), record][-KEPT:]
    write_text_atomic(run_dir / TASKS, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
