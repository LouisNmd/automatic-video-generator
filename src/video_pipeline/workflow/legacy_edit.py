"""What the montage removed by #517 put in the edit fingerprint of a video.

Nothing here draws anything. The camera of each scene, its depth and the two montages are gone, but a video assembled
and validated before is recognised by a hash that counted them: it is computed as it was, from the old keys of the
settings and of ``assembly.json``, which are still read and no longer written by anything.
"""

from __future__ import annotations

from pathlib import Path

from ..core.config import Settings
from ..core.local_models import models_available
from ..core.segments import SEGMENTS_DIR


def assembled_with_diagram(run_dir: Path) -> bool:
    """Whether the last assembly of the run joined the segments of the « schéma animé ».

    ``segments/concat.txt`` names what was joined: a video made by the removed montage names other files, and keeps
    the fingerprint it had until it is assembled again.
    """
    try:
        return "diagram_" in (run_dir / SEGMENTS_DIR / "concat.txt").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False


def scene_move(settings: Settings, index: int, chosen: str | None) -> str | None:
    """The camera move a scene had: the one chosen for it, else the automatic rotation; None = no move."""
    cfg = settings.assembler
    if not cfg.ken_burns:
        return None
    if chosen is not None:
        return None if chosen == "none" else chosen
    moves = cfg.ken_burns_moves or ["in"]
    return moves[index % len(moves)]


def scene_depth(settings: Settings, chosen: str | None, move: str | None) -> str | None:
    """The depth a 2D scene had: ``soft`` or ``strong``, or None for a flat camera."""
    value = chosen or settings.assembler.motion2d_depth
    if move is None or value == "flat" or not models_available():
        return None
    return value
