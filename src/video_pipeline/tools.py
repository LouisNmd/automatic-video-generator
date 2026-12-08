"""Where ffmpeg and ffprobe are: the one place that knows.

An app opened from the Finder does not inherit the terminal's ``PATH``, so
calling ``ffmpeg`` by name would fail there. Every command line of the engine
starts with :func:`ffmpeg` or :func:`ffprobe` instead.

Search order, for each binary:

1. ``FFMPEG_PATH`` / ``FFPROBE_PATH`` (a file, or the folder holding it);
2. the binaries shipped inside the app (``bin/`` of the app's resources);
3. next to the running Python or ``video-gen`` command (the static binaries
   Louis placed next to ``video-gen``);
4. the ``PATH``.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

TOOLS = ("ffmpeg", "ffprobe")

#: What to do when ffmpeg or ffprobe is missing (no Homebrew on an Intel Mac).
FFMPEG_HELP = (
    "FFmpeg est introuvable (ffmpeg et ffprobe sont nécessaires, avec libass pour les sous-titres). "
    "Sur Mac Intel : téléchargez les versions statiques de ffmpeg et de ffprobe sur https://evermeet.cx/ffmpeg/, "
    "décompressez-les et placez les deux fichiers à côté de la commande video-gen "
    "(dossier bin/ de votre environnement Python), ou indiquez leur chemin dans FFMPEG_PATH et FFPROBE_PATH. "
    "Puis vérifiez avec : video-gen check"
)


class ToolNotFoundError(RuntimeError):
    """ffmpeg or ffprobe could not be found anywhere."""


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def candidates(name: str) -> list[Path]:
    """Every place where ``name`` is looked for, in order (the ``PATH`` excepted)."""
    found: list[Path] = []
    forced = os.getenv(f"{name.upper()}_PATH", "").strip()
    if forced:
        path = Path(forced).expanduser()
        found.append(path / name if path.is_dir() else path)
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        found.append(Path(bundled) / "bin" / name)
    folders = [Path(sys.executable).parent]
    # The video-gen script, when it was started by its path (not a bare name resolved from the PATH).
    if sys.argv and sys.argv[0] and Path(sys.argv[0]).parent != Path("."):
        folders.append(Path(sys.argv[0]).parent)
    return found + [folder / name for folder in folders]


def find_tool(name: str) -> Path | None:
    """Full path of ``name`` (``ffmpeg`` or ``ffprobe``), or None if it is nowhere."""
    for path in candidates(name):
        if _executable(path):
            return path.resolve()
    on_path = shutil.which(name)
    return Path(on_path) if on_path else None


def tool(name: str) -> str:
    """Full path of ``name``, to start a command line with.

    Raises:
        ToolNotFoundError: with a French message saying what to install and where.
    """
    path = find_tool(name)
    if path is None:
        raise ToolNotFoundError(FFMPEG_HELP)
    return str(path)


def ffmpeg() -> str:
    return tool("ffmpeg")


def ffprobe() -> str:
    return tool("ffprobe")


def missing_tools() -> list[str]:
    return [name for name in TOOLS if find_tool(name) is None]
