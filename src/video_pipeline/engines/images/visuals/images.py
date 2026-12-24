"""Image files: hashes, sizes, thumbnails and labels (ffmpeg)."""

from __future__ import annotations

from pathlib import Path

from ....connectors import ffmpeg as ffmpeg_runner
from ....connectors.ffmpeg import escape_filter_path
from ....core.tools import ffmpeg


def _ffmpeg(*args: str) -> None:
    ffmpeg_runner.run([ffmpeg(), "-v", "error", "-y", *args], check=True)


def image_size(path: Path) -> tuple[int, int]:
    return ffmpeg_runner.stream_size(path)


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
