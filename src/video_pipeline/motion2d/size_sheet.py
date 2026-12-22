"""The same 2D scene at several character heights, side by side, to choose by eye (#278). Free and local."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from .. import run_state as rs
from ..config import Settings, resource_path
from ..scene_render import load_inputs
from ..tools import ffmpeg
from .recipes import renderer
from .render import is_2d, scene_setup
from .table import FRAMINGS

#: Shares of the height compared, the old value first, the new default second.
HEIGHTS = {"medium": (0.45, 0.60, 0.55, 0.65), "wide": (0.30, 0.38, 0.34, 0.45)}
#: The plan types that stand a whole character on the ground.
STANDING_RECIPES = ("presence", "entrance")
_TILE = (360, 640)


def sheet_path(run_dir: Path, index: int) -> Path:
    """A derived file: in no cache key and no fingerprint."""
    return run_dir / rs.VISUALS_DIR / "layers" / f"taille_scene_{index + 1:02d}.png"


def size_sheet(settings: Settings, run_dir: Path, index: int) -> Path:
    """Render one frame of scene ``index`` at each height, one at a time (8 GB of memory), and label them.

    Raises:
        ValueError: when the scene is not a 2D scene with a standing character (French message).
    """
    inputs = load_inputs(settings, run_dir)
    if not (0 <= index < len(inputs.frames)) or not is_2d(run_dir, index, inputs.clips[index] is not None):
        raise ValueError(f"La scène {index + 1} n'est pas dessinée par le moteur 2D.")
    setup = scene_setup(settings, run_dir, index, inputs).inputs
    if setup.recipe not in STANDING_RECIPES or FRAMINGS[setup.framing].height is None:
        raise ValueError(f"La scène {index + 1} n'a pas de personnage debout à comparer.")
    heights = HEIGHTS[setup.framing]
    tiles = []
    for height in heights:
        # The last frame: an entrance starts with the character off screen.
        frame = renderer(replace(setup, height=height, size=None))(setup.frames - 1)
        tiles.append(cv2.resize(frame, _TILE, interpolation=cv2.INTER_AREA))
    labels = [f"{round(h * 100)} %" for h in heights]
    labels[0] += " : ancien"
    labels[1] += " : nouveau"
    target = sheet_path(run_dir, index)
    _labelled(np.hstack(tiles), labels, target)
    return target


def _labelled(sheet: np.ndarray, labels: list[str], target: Path) -> None:
    """Write the sheet with French labels, drawn by libass (OpenCV has no accents)."""
    width, height = sheet.shape[1], sheet.shape[0]
    font_dir = resource_path("assets/fonts")
    events = "".join(
        f"Dialogue: 0,0:00:00.00,0:00:05.00,L,,0,0,0,,{{\\pos({i * _TILE[0] + _TILE[0] // 2},30)}}{label}\n"
        for i, label in enumerate(labels)
    )
    ass = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BorderStyle, Outline, Alignment\n"
        "Style: L,Montserrat,30,&H00FFFFFF,&H00000000,1,3,5\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + events
    )
    with tempfile.TemporaryDirectory() as tmp:
        cv2.imwrite(str(Path(tmp) / "sheet.png"), sheet)
        (Path(tmp) / "labels.ass").write_text(ass, encoding="utf-8")
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-y",
                "-i",
                "sheet.png",
                "-vf",
                f"ass=labels.ass:fontsdir={font_dir}",
                "-frames:v",
                "1",
                str(target.resolve()),
            ],
            cwd=tmp,
            check=True,
            capture_output=True,
        )
