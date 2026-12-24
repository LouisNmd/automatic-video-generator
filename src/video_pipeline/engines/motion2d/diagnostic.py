"""Rendu de diagnostic : prouve que le moteur 2D tourne (ici, dans l'app empaquetée, sur le Mac de Louis).

Tout est généré : une image dessinée par le code, animée une seconde par le moteur et encodée par FFmpeg.
Aucun fichier de Louis, aucun réseau, aucun appel payant.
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

from ...core.camera import plan_camera_2d
from ...core.config import Settings
from ...core.local_models import models_available
from .layer import Canvas
from .lit import breathing
from .parallax import measure, prepare
from .table import CANVAS
from .writer import FrameWriter

__all__ = ["peak_memory_mb", "render_check", "report_lines"]

SECONDS = 1.0


def peak_memory_mb() -> float:
    """Mémoire maximale du processus, en Mo (``ru_maxrss`` est en octets sous macOS, en Ko sous Linux)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def _drawing(canvas: Canvas) -> Any:
    """Une image synthétique : un ciel, un sol et une forme."""
    h, w = canvas.height, canvas.width
    picture = np.zeros((h, w, 3), np.uint8)
    picture[:] = (170, 120, 70)
    cv2.rectangle(picture, (0, int(h * 0.7)), (w, h), (90, 140, 90), -1)
    cv2.ellipse(picture, (w // 2, int(h * 0.62)), (w // 10, h // 9), 0, 0, 360, (40, 60, 200), -1, cv2.LINE_AA)
    return picture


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
    picture = _drawing(CANVAS)  # the effects work at the size of the engine
    light = breathing(picture, SECONDS)
    with tempfile.TemporaryDirectory() as tmp:
        out = target or Path(tmp) / "diagnostic.mp4"
        with FrameWriter(out, canvas, fps, frames) as writer:
            for i in range(frames):
                writer.write(
                    np.asarray(cv2.resize(light(picture, i / fps), (width, height), interpolation=cv2.INTER_AREA))
                )
        size = out.stat().st_size
        # The packaged app must be able to load both models and measure a drawing (#422).
        depth = False
        if models_available():
            camera = plan_camera_2d(settings, frames, "in")
            depth = prepare(measure(picture, Path(tmp) / "depth"), "soft", camera).frames > 0
    return {
        "depth": depth,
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
        "  profondeur (parallaxe) : "
        + ("modèles chargés" if result["depth"] else "modèles absents, caméra à plat (scripts/fetch_models.py)"),
    ]
