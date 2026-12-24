"""Putting an archive picture on a scene, and taking it off. No file is ever deleted."""

from __future__ import annotations

import os
from pathlib import Path

from ....connectors import wikimedia as commons
from ....core import run_state as rs
from ....core.config import Settings
from ....core.scene2d_choices import SceneChoice, load_choices, save_choices
from ...clips.generator import ClipGenerator
from ..visuals import KeyframeGenerator, history
from ..visuals.models import MANUAL, ImageEntry
from . import records

_SUFFIXES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_MAGIC = {".jpg": b"\xff\xd8\xff", ".png": b"\x89PNG", ".webp": b"RIFF"}


def use(run_dir: Path, settings: Settings, scene: int, title: str) -> records.Record:
    """Fetch the picture ``title`` and make it the image of ``scene``.

    Raises:
        ValueError: with a French message.
        commons.ArchiveError: when Commons refuses or cannot be reached.
    """
    shown = records.active(run_dir)
    limit = settings.archive.max_per_video
    if scene not in shown and len(shown) >= limit:
        where = ", ".join(str(i + 1) for i in sorted(shown))
        raise ValueError(f"Une vidéo a au plus {limit} image(s) d'archive : retirez d'abord celle de la scène {where}.")
    found = commons.picture(title, list(settings.archive.licenses))
    data = commons.fetch_image(found)
    suffix = _SUFFIXES[found.mime]
    if not data.startswith(_MAGIC[suffix]):
        raise ValueError("Le fichier reçu n'est pas l'image annoncée : il n'est pas utilisé.")
    records.credit_text(found)  # refused before anything moves when the credit cannot be written

    visuals = run_dir / rs.VISUALS_DIR
    visuals.mkdir(exist_ok=True)
    index = KeyframeGenerator.load_index(visuals)
    stem = visuals / f"scene_{scene:02d}"
    history.archive(visuals, stem, index.scenes.get(str(scene)))
    target = stem.with_suffix(suffix)
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    os.replace(part, target)

    choices = load_choices(visuals)
    choice = choices.scenes.get(str(scene), SceneChoice())
    previous = shown[scene].previous_mode if scene in shown else choice.mode
    record = records.add(run_dir, scene, target, found, previous)
    index.scenes[str(scene)] = ImageEntry(key="archive", file=target.name, kind=MANUAL, sha256=record.sha256)
    KeyframeGenerator.save_index(visuals, index)
    choice.mode = "still"  # the 2D engine leaves the picture alone
    choices.scenes[str(scene)] = choice
    save_choices(visuals, choices)
    clips = run_dir / rs.CLIPS_DIR
    selected = ClipGenerator.selection(clips)
    if selected is not None and scene in selected:
        ClipGenerator.set_selection(clips, [i for i in selected if i != scene], max(selected) + 1)
    records.sync_credits(run_dir)
    return record


def remove(run_dir: Path, scene: int) -> None:
    """Take the archive off ``scene``: the picture goes to the history and the scene is to be drawn again."""
    record = records.active(run_dir).get(scene)
    if record is None:
        raise ValueError(f"La scène {scene + 1} n'a pas d'image d'archive.")
    visuals = run_dir / rs.VISUALS_DIR
    index = KeyframeGenerator.load_index(visuals)
    history.archive(visuals, visuals / f"scene_{scene:02d}", index.scenes.pop(str(scene), None))
    KeyframeGenerator.save_index(visuals, index)
    choices = load_choices(visuals)
    choice = choices.scenes.get(str(scene), SceneChoice())
    choice.mode = record.previous_mode  # type: ignore[assignment]
    choices.scenes[str(scene)] = choice
    save_choices(visuals, choices)
    records.sync_credits(run_dir)
