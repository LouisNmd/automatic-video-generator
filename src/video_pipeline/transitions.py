"""The slide between two scenes (#306): drawn on the first frames of the arriving scene, over the last frame of the
one before.

Nothing overlaps: the arriving scene starts at the same instant and lasts the same number of frames as without the
effect, so every cut and the voice stay where they are (#82). No sound and no flash are added.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .core.tools import ffmpeg

__all__ = ["MIN_CUTS_BETWEEN", "limit_transitions", "slide_command", "suggestions", "write_slide"]

#: At most one transition every this many cuts.
MIN_CUTS_BETWEEN = 3


def limit_transitions(wanted: list[int], count: int) -> tuple[list[int], list[str]]:
    """The scenes (0-based) that keep their transition, and why the others lose it (French)."""
    kept: list[int] = []
    removed: list[int] = []
    warnings: list[str] = []
    for index in sorted(set(wanted)):
        if index == 0:
            warnings.append("pas de transition en scène 1 : la vidéo ouvre directement sur son image")
        elif index < count:
            if kept and index - kept[-1] < MIN_CUTS_BETWEEN:
                removed.append(index)
            else:
                kept.append(index)
    if removed:
        names = ", ".join(str(i + 1) for i in removed)
        warnings.append(f"transition retirée en scène {names} : une au plus toutes les {MIN_CUTS_BETWEEN} coupures")
    return kept, warnings


def suggestions(beats: list[str | None]) -> list[int]:
    """The cuts where the part of the story changes, within the limit."""
    changes = [i for i in range(1, len(beats)) if beats[i] and beats[i - 1] and beats[i] != beats[i - 1]]
    return limit_transitions(changes, len(beats))[0]


def slide_command(last_frame: Path, scene: Path, target: Path, frames: int, fps: int, slide: int) -> list[str]:
    """``scene`` entering from the right over ``last_frame`` during its first ``slide`` frames, speeding up."""
    slide = max(1, min(slide, frames - 1))
    x = f"if(lt(n\\,{slide})\\,W*(1-pow((n+1)/{slide + 1}\\,2))\\,0)"
    return [
        ffmpeg(), "-v", "error", "-y",
        "-loop", "1", "-framerate", str(fps), "-i", str(last_frame),
        "-i", str(scene),
        "-filter_complex", f"[0:v]setsar=1[bg];[bg][1:v]overlay=x='{x}':y=0:shortest=1,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-r", str(fps), "-frames:v", str(frames),
        str(target),
    ]  # fmt: skip


def write_slide(previous: Path, previous_frames: int, scene: Path, target: Path, frames: int, fps: int, n: int) -> bool:
    """Write ``target``; ``False`` (and nothing left behind) when FFmpeg fails."""
    last = target.with_suffix(".png")
    new = target.with_name(target.stem + ".new.mp4")
    grab = [ffmpeg(), "-v", "error", "-y", "-i", str(previous), "-vf", f"select=eq(n\\,{previous_frames - 1})"]
    done = subprocess.run([*grab, "-frames:v", "1", str(last)], capture_output=True, text=True).returncode == 0
    if done and last.is_file():
        done = subprocess.run(slide_command(last, scene, new, frames, fps, n), capture_output=True).returncode == 0
    else:
        done = False
    last.unlink(missing_ok=True)
    if done:
        new.replace(target)
    else:
        new.unlink(missing_ok=True)
    return done
