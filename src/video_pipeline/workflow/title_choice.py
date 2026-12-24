"""The title and thumbnail text chosen among the proposals."""

from __future__ import annotations

from pathlib import Path

from ..core import run_files
from ..core.config import Settings
from ..core.run_lock import run_lock
from ..engines.titles.title_engine import read_titles
from . import editing


def choose(run_dir: Path, settings: Settings, title: str | None, thumbnail: str | None) -> None:
    """The title goes into the script (the same way as « Modifier les textes »), the text into titles.json. Free.

    Raises:
        ValueError: a title the script cannot take; nothing is written.
    """
    with run_lock(run_dir, "titles"):
        if title is not None:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, editing.ScriptPatch(title=title))
            if raw != before:
                editing.save_edited(run_dir, settings, before, raw)
        data = read_titles(run_dir)
        if title is not None:
            data.chosen.title = title
        if thumbnail is not None:
            data.chosen.thumbnail = " ".join(thumbnail.split()) or None
        data.save(run_dir)
