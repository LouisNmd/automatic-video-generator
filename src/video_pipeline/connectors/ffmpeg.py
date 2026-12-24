"""Running ffmpeg and ffprobe: the one place that starts them (``motion2d/writer.py`` pipes frames itself).

The command lines belong to the callers, which start them with :func:`..core.tools.ffmpeg` or ``ffprobe``; so do
the French error messages, different for each step.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..core.tools import ffprobe


def run(
    command: Sequence[str], *, check: bool = False, timeout: float | None = None, text: bool = True
) -> subprocess.CompletedProcess[Any]:
    """Run one ffmpeg or ffprobe command, its output captured (decoded unless ``text`` is False)."""
    return subprocess.run(list(command), capture_output=True, text=text, check=check, timeout=timeout)


def stream_size(path: Path) -> tuple[int, int]:
    """Width and height of the first video stream (or picture) of a file."""
    command = [ffprobe(), "-v", "error", "-select_streams", "v:0"]
    command += ["-show_entries", "stream=width,height", "-of", "json", str(path)]
    stream = json.loads(run(command, check=True).stdout)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def probe_duration(media_path: Path) -> float:
    """Return the duration in seconds of an audio/video file using ffprobe."""
    result = run(
        [
            ffprobe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(media_path),
        ],
        check=True,
    )
    return float(json.loads(result.stdout)["format"]["duration"])


def escape_filter_path(path: Path | str) -> str:
    """Escape a file path so it can be used as an FFmpeg filter option value.

    FFmpeg parses filter graphs on two levels (option value, then graph), so
    special characters (``:``, ``'``, ``,``, ``;``, ``[``, ``]``, ``\\``) must be
    escaped twice. Windows backslashes are turned into forward slashes.
    """
    value = str(path).replace("\\", "/")
    for char in ("\\", "'", ":"):
        value = value.replace(char, "\\" + char)
    for char in ("\\", "'", "[", "]", ",", ";"):
        value = value.replace(char, "\\" + char)
    return value
