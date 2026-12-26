"""What the final video was assembled with, and why it is to reassemble (#230, #504).

The edit choices have their fingerprint (``edit_fingerprint``); the pictures and the voice are not part of it, so that
redoing them does not send the Montage stage back. Here they are recorded scene by scene, only to say on the page
that ``final.mp4`` still shows the old ones. Nothing is invalidated by this.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from ..core import run_state as rs
from ..core.config import Settings
from ..core.run_files import scene_image
from ..core.run_state import RunState
from ..engines.montage.preview_state import PreviewState
from ..engines.voice.pauses import unpaused_hash
from .fingerprints import edit_fingerprint

__all__ = ["record", "why_outdated"]


def _voice(run_dir: Path) -> str:
    # Without its pauses and its speed: those are edit choices, with their own message.
    return unpaused_hash(run_dir) if (run_dir / rs.VOICE).is_file() else ""


def record(run_dir: Path, settings: Settings, state: RunState) -> None:
    """Note in ``state`` what the video just assembled shows and plays."""
    previews = PreviewState(settings, run_dir)
    state.assembled = {"scenes": [previews.shown(i) for i in range(previews.count)], "voice": _voice(run_dir)}


def _changed_scenes(run_dir: Path, settings: Settings, assembled: dict[str, Any] | None, final: Path) -> list[int]:
    previews = PreviewState(settings, run_dir)
    if assembled is None:
        # A video assembled before the record: only a hint, a picture newer than the video.
        made = final.stat().st_mtime_ns
        images = [scene_image(run_dir / rs.VISUALS_DIR, i) for i in range(previews.count)]
        return [i for i, image in enumerate(images) if image is not None and image.stat().st_mtime_ns > made]
    before = assembled.get("scenes") or []
    return [i for i in range(previews.count) if i >= len(before) or previews.shown(i) != before[i]]


def _numbers(scenes: list[int]) -> str:
    names = [str(i + 1) for i in scenes]
    return f"{', '.join(names[:-1])} et {names[-1]}"


def why_outdated(run_dir: Path, settings: Settings) -> tuple[list[int], str | None]:
    """The scenes whose picture changed since the assembly, and the sentence to show (None: the video is up to date).

    Never raises: a hint must not stop a page from opening.
    """
    final = run_dir / rs.FINAL
    if not final.is_file():
        return [], None
    try:
        state = RunState.load(run_dir)
        try:
            scenes = _changed_scenes(run_dir, settings, state.assembled, final)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            logger.debug(f"Images non comparées à la vidéo : {e}")
            scenes = []
        if len(scenes) == 1:
            return scenes, (
                f"L'image de la scène {scenes[0] + 1} a changé depuis l'assemblage : "
                "réassemblez pour la voir dans la vidéo."
            )
        if scenes:
            return scenes, (
                f"Les images des scènes {_numbers(scenes)} ont changé depuis l'assemblage : "
                "réassemblez pour les voir dans la vidéo."
            )
        if state.assembled and state.assembled.get("voice") != _voice(run_dir):
            return [], "La voix a changé depuis l'assemblage : réassemblez pour l'entendre dans la vidéo."
        if state.edit_fingerprint and state.edit_fingerprint != edit_fingerprint(run_dir, settings):
            return [], "Un réglage a changé depuis l'assemblage : réassemblez la vidéo pour qu'il compte."
    except Exception as e:
        logger.debug(f"État de la vidéo assemblée inconnu : {e}")
    return [], None
