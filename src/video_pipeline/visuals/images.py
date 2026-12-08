"""Image files: hashes, sizes, thumbnails and labels (ffmpeg)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from ..tools import ffmpeg, ffprobe
from ..utils import escape_filter_path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ffmpeg(*args: str) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", *args], check=True, capture_output=True, text=True)


def image_size(path: Path) -> tuple[int, int]:
    probe = subprocess.run(
        [
            ffprobe(),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def make_thumb(source: Path, target: Path, size: int = 512) -> Path:
    """Small JPEG (at most ``size`` px a side) for the judge and the contact sheet."""
    target.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(
        "-i",
        str(source),
        "-vf",
        f"scale='min({size},iw)':'min({size},ih)':force_original_aspect_ratio=decrease",
        "-frames:v",
        "1",
        "-q:v",
        "4",
        str(target),
    )
    return target


def _drawtext_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace("%", "\\%")


def add_label(source: Path, target: Path, text: str, fonts_dir: Path | None = None) -> Path:
    """Write ``text`` in a dark box near the top of the image (kept clear of the captions)."""
    font = next(iter(sorted(fonts_dir.glob("*.[ot]tf"))), None) if fonts_dir and fonts_dir.is_dir() else None
    options = [
        f"text='{_drawtext_escape(text)}'",
        "fontcolor=white",
        "fontsize=h*0.022",
        "box=1",
        "boxcolor=black@0.55",
        "boxborderw=14",
        "x=(w-text_w)/2",
        "y=h*0.12",
    ]
    if font is not None:
        options.insert(0, f"fontfile={escape_filter_path(font)}")
    _ffmpeg("-i", str(source), "-vf", "drawtext=" + ":".join(options), "-frames:v", "1", "-q:v", "2", str(target))
    return target
