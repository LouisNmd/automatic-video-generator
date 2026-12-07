"""Image files: download, thumbnails, alternative crops and labels (ffmpeg)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..utils import escape_filter_path
from .providers import USER_AGENT

_MAGIC = {
    b"\xff\xd8\xff": ".jpg",
    b"\x89PNG": ".png",
    b"RIFF": ".webp",
    b"GIF8": ".gif",
    b"II*\x00": ".tif",
    b"MM\x00*": ".tif",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True, text=True)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)
def fetch_image(url: str, target: Path) -> Path:
    """Download an image to ``target`` (JPEG or PNG; other formats are converted to JPEG).

    The suffix of ``target`` is replaced by the real one.

    Raises:
        ValueError: if the URL does not return an image.
    """
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=40)
    resp.raise_for_status()
    suffix = next((s for magic, s in _MAGIC.items() if resp.content.startswith(magic)), None)
    if suffix is None:
        raise ValueError(f"pas une image ({resp.headers.get('content-type', '?')}) : {url}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if suffix in (".jpg", ".png"):
        path = target.with_suffix(suffix)
        path.write_bytes(resp.content)
        return path
    raw = target.with_suffix(suffix)
    raw.write_bytes(resp.content)
    path = target.with_suffix(".jpg")
    _ffmpeg("-i", str(raw), "-frames:v", "1", "-q:v", "2", str(path))
    raw.unlink()
    return path


def image_size(path: Path) -> tuple[int, int]:
    probe = subprocess.run(
        [
            "ffprobe",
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


def crop_variant(source: Path, target: Path, variant: int, zoom: float = 0.62) -> Path:
    """Crop a part of ``source`` so a reused image does not look like the same shot.

    ``variant`` picks the part: top, bottom, left or right.
    """
    width, height = image_size(source)
    if min(width, height) * zoom < 400:
        zoom = 0.8
    cw, ch = int(width * zoom) // 2 * 2, int(height * zoom) // 2 * 2
    anchors = [
        ((width - cw) // 2, 0),
        ((width - cw) // 2, height - ch),
        (0, (height - ch) // 2),
        (width - cw, (height - ch) // 2),
    ]
    x, y = anchors[variant % len(anchors)]
    _ffmpeg("-i", str(source), "-vf", f"crop={cw}:{ch}:{x}:{y}", "-frames:v", "1", "-q:v", "2", str(target))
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
