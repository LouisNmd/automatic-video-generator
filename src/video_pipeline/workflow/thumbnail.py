"""Make cover.png: the background drawn by the 2D engine, then the title laid on it (#424)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2

from ..core import cover_data
from ..core.drawings import LAYERS_DIR
from ..core.files import write_json_atomic
from ..core.scene_picture import shown_image
from ..engines.motion2d.layer import load_bgr
from ..engines.motion2d.recipes import decor_canvas
from ..engines.motion2d.thumbnail import make_background
from ..engines.publishing import cover


def create(run_dir: Path, script: dict[str, Any], choices: cover_data.Choices) -> Path:
    """Make the background if its inputs changed, then lay the title: ``cover.png``. The caller holds the run lock."""
    scene = cover.scene_of(run_dir, script, choices)
    key = cover.background_key(run_dir, script, choices)
    if cover_data.read_background(run_dir, key) is None:
        drawing = shown_image(run_dir / "visuals", scene)
        assert drawing is not None  # checked by scene_of
        picture = decor_canvas(load_bgr(drawing), 1.0)
        image, info = make_background(
            picture, cover.characters_in(script, scene), choices, run_dir / "visuals" / LAYERS_DIR / "depth"
        )
        target, side = cover_data.background_files(run_dir, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        for old in target.parent.glob("base-*"):
            old.unlink()
        partial = target.with_name("base-new.png")
        if not cv2.imwrite(str(partial), image):
            raise ValueError("Le fond de la miniature n'a pas pu être écrit (disque plein ?).")
        partial.replace(target)
        write_json_atomic(side, info.model_dump(mode="json"))
    return cover.compose(run_dir, script, choices)
