"""Rendu de diagnostic : prouve que le moteur 2D tourne (ici, dans l'app empaquetée, sur le Mac de Louis).

Tout est généré : un décor et un « personnage » sur fond vert dessinés par le code, détourés, posés, animés
une seconde, encodés par FFmpeg. Aucun fichier de Louis, aucun réseau, aucun appel payant.
"""

from __future__ import annotations

import resource
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..config import Settings
from .curves import smooth
from .layer import Canvas, camera, compose, opaque, pose, put
from .matte import matte
from .writer import FrameWriter

__all__ = ["peak_memory_mb", "render_check", "report_lines"]

SECONDS = 1.0


def peak_memory_mb() -> float:
    """Mémoire maximale du processus, en Mo (``ru_maxrss`` est en octets sous macOS, en Ko sous Linux)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def _drawings(canvas: Canvas) -> tuple[Any, Any]:
    """Un décor opaque et un personnage sur fond vert, tous deux synthétiques."""
    h, w = canvas.height, canvas.width
    sky = np.zeros((h, w, 3), np.uint8)
    sky[:] = (170, 120, 70)
    cv2.rectangle(sky, (0, int(h * 0.7)), (w, h), (90, 140, 90), -1)
    figure = np.zeros((h // 3, w // 4, 3), np.uint8)
    figure[:] = (0, 255, 0)
    cv2.ellipse(
        figure,
        (figure.shape[1] // 2, figure.shape[0] // 2),
        (figure.shape[1] // 3, figure.shape[0] // 2 - 8),
        0,
        0,
        360,
        (40, 60, 200),
        -1,
    )
    cv2.ellipse(
        figure,
        (figure.shape[1] // 2, figure.shape[0] // 2),
        (figure.shape[1] // 3, figure.shape[0] // 2 - 8),
        0,
        0,
        360,
        (14, 14, 16),
        6,
    )
    return opaque(sky), matte(figure).layer


def render_check(settings: Settings, target: Path | None = None) -> dict[str, Any]:
    """Rend une seconde et renvoie les chiffres que Louis relèvera : durée, mémoire maximale, images, taille.

    Args:
        settings: réglages (taille et cadence viennent de ``assembler``).
        target: fichier de sortie ; un dossier temporaire jetable par défaut.
    """
    width, height = settings.assembler.size
    canvas, fps = Canvas(width, height), settings.assembler.fps
    frames = round(SECONDS * fps)
    started = time.perf_counter()
    background, character = _drawings(canvas)
    with tempfile.TemporaryDirectory() as tmp:
        out = target or Path(tmp) / "diagnostic.mp4"
        with FrameWriter(out, canvas, fps, frames) as writer:
            for i in range(frames):
                u = smooth(i / max(1, frames - 1))
                frame = np.zeros((height, width, 3), np.uint8)
                cam = camera(canvas, 1 + 0.05 * u)
                put(
                    frame,
                    background,
                    compose(pose(width / 2, height, 1, px=background.shape[1] / 2, py=background.shape[0]), cam),
                )
                put(
                    frame,
                    character,
                    compose(
                        pose(
                            width * (0.3 + 0.4 * u),
                            height * 0.8,
                            1,
                            rot=6 * (u - 0.5),
                            px=character.shape[1] / 2,
                            py=character.shape[0],
                        ),
                        cam,
                    ),
                )
                writer.write(frame)
        size = out.stat().st_size
    return {
        "numpy": np.__version__,
        "opencv": cv2.__version__,
        "frames": frames,
        "size": f"{width}x{height}",
        "seconds": round(time.perf_counter() - started, 2),
        "peak_memory_mb": round(peak_memory_mb()),
        "bytes": size,
    }


def report_lines(settings: Settings) -> list[str]:
    """Lignes de ``video-gen check`` : versions des bibliothèques et rendu de diagnostic (ou la raison de l'échec)."""
    from . import MotionUnavailableError, require

    try:
        require()
        result = render_check(settings)
    except MotionUnavailableError as e:
        return [f"Moteur 2D     : INDISPONIBLE — {e}"]
    except Exception as e:
        return [f"Moteur 2D     : ÉCHEC du rendu de diagnostic — {e}"]
    return [
        f"Moteur 2D     : NumPy {result['numpy']}, OpenCV {result['opencv']}",
        f"  rendu de {result['frames']} images en {result['size']} : {result['seconds']} s, "
        f"mémoire maximale {result['peak_memory_mb']} Mo",
    ]
