"""Does the clip of the hook move in its first second? (ticket #110)

The *start* of a movement captures attention automatically, a still picture does not (Abrams & Christ 2003; debated
for smooth movements), and the decision to stay is taken in the first seconds. So a hook clip that hardly moves at
the start is worth a warning at the Animation stage. Nothing here is paid: it compares successive frames of the
clip already on disk, with ffmpeg only.

The measure is the mean absolute difference between two successive frames (grey, 0-255, picture reduced to 64x36),
averaged over the first second. Calibrated on synthetic clips: a still picture gives 0, a small object slowly crossing
the picture about 0.2, a busy moving picture above 2. :data:`MIN_MOTION` is a first guess to adjust on real clips.
"""

from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

from loguru import logger

from ...connectors import ffmpeg as ffmpeg_runner
from ...core.tools import ffmpeg

#: Seconds measured from the start of the clip.
WINDOW_SECONDS = 1.0
_YAVG = re.compile(r"lavfi\.signalstats\.YAVG=([0-9.]+)")


@lru_cache(maxsize=64)
def _score(path: str, mtime_ns: int, size: int, window: float) -> float | None:
    # mtime and size are part of the key: a clip redone in place is measured again.
    command = [
        ffmpeg(),
        "-v",
        "error",
        "-t",
        f"{window:g}",
        "-i",
        path,
        "-vf",
        "scale=64:36,format=gray,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
        "-an",
        "-f",
        "null",
        "-",
    ]
    try:
        result = ffmpeg_runner.run(command, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning(f"Mouvement du clip non mesuré : {e}")
        return None
    values = [float(v) for v in _YAVG.findall(result.stdout)]
    if result.returncode != 0 or not values:
        return None
    return sum(values) / len(values)


def motion_score(clip: Path, window: float = WINDOW_SECONDS) -> float | None:
    """Mean frame-to-frame difference over the first ``window`` seconds, or None when it cannot be measured."""
    try:
        stat = clip.stat()
    except OSError:
        return None
    return _score(str(clip), stat.st_mtime_ns, stat.st_size, window)


def hook_motion_warning(clip: Path, minimum: float) -> str | None:
    """A French warning when the hook clip hardly moves in its first second, else None (never blocking)."""
    score = motion_score(clip)
    if score is None or score >= minimum:
        return None
    return (
        "Le clip du hook bouge à peine dans sa première seconde : le début d'un mouvement retient le regard. "
        "Réécrivez l'animation de la scène 1 pour que l'action commence tout de suite."
    )
