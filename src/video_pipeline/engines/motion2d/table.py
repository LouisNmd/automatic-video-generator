"""The video format of the engine, and how a drawing covers it."""

from __future__ import annotations

from .layer import Canvas

__all__ = ["BACKGROUND", "CANVAS", "FPS_DEFAULT", "cover"]

#: The video format (the whole engine draws 1080 × 1920 frames).
CANVAS = Canvas(1080, 1920)
FPS_DEFAULT = 30
#: How much a place is enlarged beyond the frame.
BACKGROUND = 1.03


def cover(image_shape: tuple[int, ...], zoom: float, canvas: Canvas = CANVAS) -> float:
    """The scale at which an image covers the whole canvas, times ``zoom``."""
    h, w = image_shape[:2]
    return max(canvas.width / w, canvas.height / h) * zoom
