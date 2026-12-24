"""Utility functions for the video pipeline."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..core.tools import ffprobe


def probe_duration(media_path: Path) -> float:
    """Return the duration in seconds of an audio/video file using ffprobe."""
    result = subprocess.run(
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
        capture_output=True,
        text=True,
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
