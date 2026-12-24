"""Écriture d'un segment : les images sont envoyées à FFmpeg par l'entrée standard (``rawvideo`` bgr24).

Mêmes réglages d'encodage que ``scene_render.py`` (``SEGMENT_CRF``, ``SEGMENT_PRESET``, taille et cadence de
``assembler``). Le nombre d'images est **imposé** (``frame_counts`` en donne le total exact) : jamais d'arrondi
scène par scène. Une seule image est en mémoire à la fois.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import TracebackType

from ...core.tools import ffmpeg
from ..montage.scene_render import SEGMENT_CRF, SEGMENT_PRESET
from .layer import Canvas, Image

__all__ = ["FrameWriter"]


class FrameWriter:
    """Gestionnaire de contexte qui encode des images BGR 8 bits en un fichier ``.mp4`` sans son.

    Args:
        target: fichier final (écrit à côté sous un nom temporaire, puis renommé : jamais de fichier à moitié écrit).
        canvas: taille des images.
        fps: cadence.
        frames: nombre d'images attendu ; en écrire plus ou moins est une erreur.
        vf: filtres FFmpeg appliqués aux images (le flash blanc du début de scène, par exemple).
    """

    def __init__(self, target: Path, canvas: Canvas, fps: int, frames: int, vf: str = "", threads: int = 0) -> None:
        self.target, self.canvas, self.fps, self.frames, self.vf = target, canvas, fps, frames, vf
        self.threads = threads
        self._written = 0
        self._tmp = target.with_name(target.stem + ".new.mp4")
        self._process: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> FrameWriter:
        self.target.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            ffmpeg(), "-v", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{self.canvas.width}x{self.canvas.height}",
            "-r", str(self.fps), "-i", "-",
            *(["-vf", self.vf] if self.vf else []),
            "-an", "-c:v", "libx264", "-preset", SEGMENT_PRESET, "-crf", str(SEGMENT_CRF),
            "-pix_fmt", "yuv420p", "-frames:v", str(self.frames), "-threads", str(self.threads),
            # Deux rendus des mêmes images donnent le même fichier : ni date ni version de l'encodeur dans le conteneur.
            "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
            str(self._tmp),
        ]  # fmt: skip
        self._process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        return self

    def write(self, frame: Image) -> None:
        """Envoie une image (BGR, de la taille du canevas)."""
        assert self._process is not None and self._process.stdin is not None
        if frame.shape[:2] != (self.canvas.height, self.canvas.width) or frame.shape[2] != 3:
            raise ValueError(f"Image de {frame.shape} au lieu de {(self.canvas.height, self.canvas.width, 3)}.")
        if self._written >= self.frames:
            raise ValueError(f"Trop d'images : {self.frames} attendues.")
        self._process.stdin.write(frame.tobytes())
        self._written += 1

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        process = self._process
        assert process is not None and process.stdin is not None
        process.stdin.close()
        stderr = process.stderr.read().decode(errors="replace") if process.stderr else ""
        code = process.wait()
        if kind is not None:  # le rendu a échoué : on ne garde rien
            self._tmp.unlink(missing_ok=True)
            return
        if code != 0:
            self._tmp.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg a échoué à l'écriture du segment : {stderr[-1000:]}")
        if self._written != self.frames:
            self._tmp.unlink(missing_ok=True)
            raise RuntimeError(f"Segment incomplet : {self._written} images écrites sur {self.frames}.")
        self._tmp.replace(self.target)
