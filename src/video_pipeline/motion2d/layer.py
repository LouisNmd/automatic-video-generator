"""Calques BGRA en alpha prémultiplié, posés par une matrice 2×3 : le cœur du moteur de composition.

Un calque est une image ``(h, w, 4)`` de ``uint8`` : bleu, vert, rouge **déjà multipliés par l'alpha**, puis alpha.
Sous cette forme, poser un calque sur une image BGR est une seule opération (``dest·(1 − α) + calque``), et
l'interpolation sous-pixel ne laisse aucun liseré clair au bord.

Toutes les fonctions sont pures : pas de réseau, pas de fichier, pas d'accès au run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

__all__ = [
    "Canvas",
    "Image",
    "camera",
    "compose",
    "mirror",
    "opaque",
    "pose",
    "put",
    "shadow",
    "tint",
    "upscale",
]

Image = NDArray[np.uint8]


@dataclass(frozen=True)
class Canvas:
    """Taille de l'image rendue, en pixels."""

    width: int
    height: int


def pose(
    x: float = 0.0,
    y: float = 0.0,
    sx: float = 1.0,
    sy: float | None = None,
    rot: float = 0.0,
    px: float = 0.0,
    py: float = 0.0,
    shear: float = 0.0,
) -> NDArray[np.float64]:
    """Matrice 2×3 qui pose le pivot ``(px, py)`` du calque en ``(x, y)``.

    L'ordre est : échelle, cisaillement, rotation (degrés, sens horaire), puis translation. Le pivot est donc
    le seul point qui ne bouge pas quand l'échelle ou la rotation changent.
    """
    sy = sx if sy is None else sy
    a = math.radians(rot)
    c, s = math.cos(a), math.sin(a)
    linear = np.array([[c, -s], [s, c]]) @ np.array([[1.0, shear], [0.0, 1.0]]) @ np.diag([sx, sy])
    translation = np.array([x, y]) - linear @ np.array([px, py])
    return np.hstack([linear, translation[:, None]])


def camera(
    canvas: Canvas, z: float = 1.0, fx: float | None = None, fy: float | None = None, dx: float = 0.0, dy: float = 0.0
) -> NDArray[np.float64]:
    """Matrice de caméra : zoom ``z`` autour du point ``(fx, fy)`` (le centre par défaut), puis décalage."""
    fx = canvas.width / 2 if fx is None else fx
    fy = canvas.height / 2 if fy is None else fy
    return np.array([[z, 0.0, fx - z * fx + dx], [0.0, z, fy - z * fy + dy]], dtype=float)


def compose(m: NDArray[np.float64], cam: NDArray[np.float64]) -> NDArray[np.float64]:
    """Applique la matrice ``m`` puis la caméra ``cam`` (deux matrices 2×3 → une seule)."""
    a = np.vstack([m, [0.0, 0.0, 1.0]])
    c = np.vstack([cam, [0.0, 0.0, 1.0]])
    return np.asarray((c @ a)[:2], dtype=np.float64)


def put(
    frame: Image,
    layer: Image,
    m: NDArray[np.float64],
    opacity: float = 1.0,
    clip: NDArray[np.uint8] | None = None,
) -> None:
    """Pose ``layer`` sur ``frame`` (BGR, modifiée sur place) par la matrice ``m``.

    Seule la zone visible est calculée : le calque est déformé dans le rectangle qui l'englobe, borné à l'image.
    ``clip`` est un masque 8 bits de la taille de l'image : ce qui est hors masque n'est pas dessiné.
    """
    height, width = frame.shape[:2]
    h, w = layer.shape[:2]
    corners = m @ np.array([[0, w, w, 0], [0, 0, h, h], [1, 1, 1, 1]], dtype=float)
    x0, y0 = max(0, int(corners[0].min()) - 1), max(0, int(corners[1].min()) - 1)
    x1, y1 = min(width, int(corners[0].max()) + 2), min(height, int(corners[1].max()) + 2)
    if x1 <= x0 or y1 <= y0:
        return
    shifted = m.copy()
    shifted[0, 2] -= x0
    shifted[1, 2] -= y0
    warped = cv2.warpAffine(
        layer,
        shifted,
        (x1 - x0, y1 - y0),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )
    if clip is not None:
        warped = cv2.bitwise_and(warped, warped, mask=clip[y0:y1, x0:x1])
    if opacity < 1:
        warped = cv2.convertScaleAbs(warped, alpha=opacity)
    inverse = cv2.bitwise_not(warped[..., 3])
    roi = frame[y0:y1, x0:x1]
    roi[:] = cv2.add(
        cv2.multiply(roi, cv2.merge([inverse] * roi.shape[2]), scale=1 / 255.0), warped[..., : roi.shape[2]]
    )


def upscale(img: Image, scale: float, sharpen: float = 0.0) -> Image:
    """Redimensionne (Lanczos pour agrandir, moyenne de zone pour réduire), avec un accent de netteté facultatif.

    Pour un calque BGRA, la couleur est reborne à l'alpha : l'interpolation ne doit pas dépasser l'alpha
    prémultiplié, sinon un liseré clair apparaît au bord.
    """
    out = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4 if scale > 1 else cv2.INTER_AREA)
    if sharpen:
        out = cv2.addWeighted(out, 1 + sharpen, cv2.GaussianBlur(out, (0, 0), 1.6 * max(1.0, scale / 1.5)), -sharpen, 0)
    if out.shape[2] == 4:
        out[..., :3] = np.minimum(out[..., :3], out[..., 3:])
    return np.asarray(out, dtype=np.uint8)


def opaque(bgr: Image) -> Image:
    """Image BGR → calque entièrement opaque."""
    return np.dstack([bgr, np.full(bgr.shape[:2], 255, np.uint8)])


def tint(layer: Image, color: tuple[float, float, float], strength: float = 1.0) -> Image:
    """Lumière d'ambiance : multiplie chaque canal de couleur par ``color`` (BGR, 1 = inchangé)."""
    out = layer.copy()
    for i in range(3):
        out[..., i] = cv2.convertScaleAbs(layer[..., i], alpha=1 + (color[i] - 1) * strength)
    return out


def mirror(layer: Image) -> Image:
    """Calque suivi de son image dans un miroir : une bande qui se répète sans couture visible."""
    return np.hstack([layer, layer[:, ::-1]])


def shadow(width: int, height: int, opacity: float = 0.45, color: tuple[int, int, int] = (28, 16, 8)) -> Image:
    """Ombre portée : une ellipse floue, prémultipliée."""
    pad = 40
    alpha = np.zeros((height + 2 * pad, width + 2 * pad), np.uint8)
    cv2.ellipse(alpha, ((width / 2 + pad, height / 2 + pad), (width, height), 0), 255, -1, cv2.LINE_AA)
    blurred = np.asarray(cv2.convertScaleAbs(cv2.GaussianBlur(alpha, (0, 0), 13), alpha=opacity), dtype=np.uint8)
    channels = [np.asarray(cv2.convertScaleAbs(blurred, alpha=c / 255), dtype=np.uint8) for c in color]
    return np.dstack([*channels, blurred])
