"""The cover proposed with the publication (ticket #118): a key frame with a character in close-up.

On Instagram photos with a face get more likes and comments (Bakhshi et al. 2014, real photos: the transfer to a
cartoon is to be checked on our own statistics). The default cover is the first key frame whose shot is a close-up
with at least one character of the cast; without such a frame, the hook (scene 0). Louis can pick another key frame
in a short list. The chosen frame is exported at 1080x1920 as ``cover.png`` in the run folder, next to ``cover.json``
(which scene it comes from). No absolute path is stored.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from ..motion_writer import write_json_atomic
from ..run_lock import run_lock
from ..tools import ffmpeg
from ..visuals import scene_image

COVER = "cover.png"
COVER_CHOICE = "cover.json"
WIDTH, HEIGHT = 1080, 1920


def _scenes(script: dict[str, Any]) -> list[dict[str, Any]]:
    scenes = script.get("scenes")
    return [s for s in scenes if isinstance(s, dict)] if isinstance(scenes, list) else []


def candidates(run_dir: Path, script: dict[str, Any]) -> list[int]:
    """The scenes (0-based) that have a key frame, in order."""
    return [i for i in range(len(_scenes(script))) if scene_image(run_dir / "visuals", i) is not None]


def _is_character_closeup(scene: dict[str, Any]) -> bool:
    raw = scene.get("shot")
    shot: dict[str, Any] = raw if isinstance(raw, dict) else {}
    frame = str(shot.get("frame") or shot.get("action") or "").lower()
    characters = shot.get("characters")
    return "close-up" in frame.replace("close up", "close-up") and bool(characters)


def default_cover(run_dir: Path, script: dict[str, Any]) -> int | None:
    """The scene proposed as cover: the first character close-up with a key frame, else the hook, else None."""
    available = candidates(run_dir, script)
    scenes = _scenes(script)
    for index in available:
        if _is_character_closeup(scenes[index]):
            return index
    return available[0] if available else None  # the first key frame is the hook


def chosen_cover(run_dir: Path, script: dict[str, Any]) -> int | None:
    """The scene Louis picked (still valid), else the default one."""
    available = candidates(run_dir, script)
    try:
        picked = json.loads((run_dir / COVER_CHOICE).read_text(encoding="utf-8")).get("scene")
    except (OSError, ValueError, AttributeError):
        picked = None
    if isinstance(picked, int) and picked in available:
        return picked
    return default_cover(run_dir, script)


def export_cover(run_dir: Path, scene: int) -> Path:
    """Crop the key frame of ``scene`` to 1080x1920 into ``cover.png`` and remember the choice (under the run lock)."""
    source = scene_image(run_dir / "visuals", scene)
    if source is None:
        raise ValueError(f"La scène {scene} n'a pas d'image clé : choisissez une autre couverture.")
    target = run_dir / COVER
    with run_lock(run_dir, "cover"):
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-y",
                "-i",
                str(source),
                "-vf",
                f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}",
                "-frames:v",
                "1",
                str(target),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        write_json_atomic(run_dir / COVER_CHOICE, {"scene": scene})
    return target
