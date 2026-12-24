"""The choices of the cover (the thumbnail of a video), saved and applied."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import cover_data, run_files
from ..core.run_lock import run_lock
from ..engines.publishing import cover


def save_choices(run_dir: Path, choices: dict[str, Any]) -> bool:
    """Keep the choices of the cover and make it when its background is there. True when it was made.

    Raises:
        ValueError: an unknown scene or a choice that cannot be drawn.
    """
    script = run_files.read_script(run_dir)
    with run_lock(run_dir, "cover"):
        kept = cover_data.Choices(**choices, made=cover.read_choices(run_dir).made)
        cover.scene_of(run_dir, script, kept)
        cover.save_choices(run_dir, kept)
        ready = cover_data.read_background(run_dir, cover.background_key(run_dir, script, kept)) is not None
        if ready:
            cover.compose(run_dir, script, kept)
    return ready
