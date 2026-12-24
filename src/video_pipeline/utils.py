"""Utility functions for the video pipeline."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

from loguru import logger

from .core.tools import ffprobe


def setup_logging(level: str = "INFO") -> None:
    """Configure loguru: console at ``level``, file log at DEBUG."""
    logger.remove()
    logger.add(
        sys.stderr,
        level=level.upper(),
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>"
        ),
    )
    from .core.config import data_path

    logger.add(data_path("logs") / "pipeline.log", rotation="10 MB", level="DEBUG")


def slugify(text: str) -> str:
    """Convert text to a filesystem-safe slug."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[-\s]+", "-", text).strip("-")[:50]


def create_run_directory(base_dir: Path, topic: str) -> Path:
    """Create a new, never reused, run directory ``{timestamp}_{slug}``."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{timestamp}_{slugify(topic) or 'video'}"
    run_dir = base_dir / name
    suffix = 2
    while run_dir.exists():
        run_dir = base_dir / f"{name}-{suffix}"
        suffix += 1
    run_dir.mkdir(parents=True)
    logger.info(f"Created run directory: {run_dir}")
    return run_dir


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
