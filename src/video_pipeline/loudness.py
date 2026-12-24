"""Level of the user's own music (ticket #150): a fixed gain towards -20 LUFS, the level of the shipped catalogue.

The shipped tracks are already normalised; a file of the user may be much louder or quieter. The integrated
loudness is measured once with ffmpeg (``loudnorm`` first pass, nothing is written), kept in
``<data>/cache/loudness.json`` by (path, size, modification time), and turned into a constant gain, bounded, that
never makes the true peak clip. No compression and no limiter: only a gain. A failed measurement means no gain and a
warning, never a failed assembly.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from loguru import logger

from .core.config import data_path
from .core.tools import ffmpeg
from .motion_writer import write_json_atomic

TARGET_LUFS = -20.0
MIN_GAIN_DB = -15.0
MAX_GAIN_DB = 12.0
#: The true peak after the gain stays below this (dBTP).
PEAK_CEILING = -1.0
CACHE = "cache/loudness.json"


def _key(path: Path) -> str | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return f"{path}|{stat.st_size}|{stat.st_mtime_ns}"


def _load() -> dict[str, dict[str, float]]:
    try:
        raw = json.loads(data_path(CACHE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def parse_loudnorm(stderr: str) -> tuple[float, float] | None:
    """``(integrated LUFS, true peak dBTP)`` from the JSON block that ``loudnorm`` prints, or None."""
    blocks = re.findall(r"\{[^{}]*\}", stderr, flags=re.S)
    for block in reversed(blocks):
        try:
            data = json.loads(block)
            lufs, peak = float(data["input_i"]), float(data["input_tp"])
        except (ValueError, KeyError, TypeError):
            continue
        if lufs == lufs and abs(lufs) != float("inf") and lufs > -70:
            return lufs, peak
    return None


def measure(path: Path) -> tuple[float, float] | None:
    """Integrated loudness and true peak of a file (cached), or None when ffmpeg could not tell."""
    key = _key(path)
    if key is None:
        return None
    cached = _load().get(key)
    if cached and "lufs" in cached and "peak" in cached:
        return float(cached["lufs"]), float(cached["peak"])
    try:
        run = subprocess.run(
            [
                ffmpeg(),
                "-hide_banner",
                "-nostats",
                "-i",
                str(path),
                "-af",
                f"loudnorm=I={TARGET_LUFS:g}:print_format=json",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug(f"Mesure du niveau impossible : {error}")
        return None
    found = parse_loudnorm(run.stderr)
    if found is None:
        return None
    cache = _load()
    cache[key] = {"lufs": found[0], "peak": found[1]}
    try:
        data_path(CACHE).parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(data_path(CACHE), cache)
    except OSError as error:
        logger.debug(f"Cache du niveau non écrit : {error}")
    return found


def gain_for(lufs: float, peak: float) -> float:
    """The gain (dB) that brings ``lufs`` to the target: bounded, and lowered if the peak would pass the ceiling."""
    gain = min(max(TARGET_LUFS - lufs, MIN_GAIN_DB), MAX_GAIN_DB)
    if peak + gain > PEAK_CEILING:
        gain = max(MIN_GAIN_DB, PEAK_CEILING - peak)
    return round(gain, 1)


def music_gain(path: Path) -> tuple[float, str | None]:
    """``(gain in dB, warning)`` for the user's own music file."""
    found = measure(path)
    if found is None:
        return 0.0, f"niveau de la musique {path.name} non mesuré : elle est utilisée telle quelle"
    return gain_for(*found), None
