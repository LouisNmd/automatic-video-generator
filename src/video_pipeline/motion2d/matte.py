"""Détourage d'un dessin sur fond vert : alpha par démélange, bord repris sur l'encre, sortie prémultipliée.

Cause du défaut du tour 2 : ``chromakey`` à 0,30 rendait semi-transparents 89 % des pixels intérieurs.
Ici, **l'intérieur reste opaque** : seuls les pixels voisins du fond (à quelques pixels d'une zone très verte)
peuvent être semi-transparents.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image

__all__ = ["DUST_PIXELS", "Matte", "matte"]

#: Les poussières de moins de ce nombre de pixels sont supprimées.
DUST_PIXELS = 60


@dataclass(frozen=True)
class Matte:
    """Résultat du détourage.

    Attributes:
        layer: calque BGRA prémultiplié.
        near: pixels voisins du fond (là où l'alpha peut être fractionnaire).
        greenness: ``g − max(r, b)`` de l'image source : ce qui sert de mesure de « vert ».
    """

    layer: Image
    near: NDArray[np.bool_]
    greenness: NDArray[np.float32]


def matte(img: Image, lo: float = 34, hi: float = 235) -> Matte:
    """Détoure ``img`` (BGR, fond ``#00FF00``).

    Args:
        img: dessin BGR 8 bits.
        lo: en dessous de cette dominante verte, le pixel est tout à fait opaque.
        hi: au-dessus, il est tout à fait transparent ; entre les deux, le démélange donne l'alpha.
    """
    f = img.astype(np.float32)
    b, g, r = cv2.split(f)
    green = g - np.maximum(r, b)
    alpha = 1 - np.clip((green - lo) / (hi - lo), 0, 1)
    # L'intérieur reste opaque : seuls les pixels à 4 px d'un vrai fond peuvent être semi-transparents.
    core = (green > 90).astype(np.uint8)
    near = cv2.dilate(core, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))) > 0
    alpha[~near] = 1
    alpha[alpha < 0.06] = 0
    divisor = np.maximum(alpha, 0.02)[..., None]
    background = np.array([0, 255, 0], np.float32)
    color = np.clip((f - (1 - alpha[..., None]) * background) / divisor, 0, 255)
    # Dominante verte retirée sur les bords : le vert ne dépasse jamais le plus fort du rouge et du bleu.
    limit = np.maximum(color[..., 0], color[..., 2])
    chan = color[..., 1]
    spill = near | (green > 25)
    chan[spill] = np.minimum(chan, limit)[spill]
    color[..., 1] = chan
    # Bord : on reprend l'encre voisine, pour ne pas garder le liseré clair d'un JPEG.
    solid = alpha > 0.95
    probe = color.copy()
    probe[~solid] = 255
    darkest = cv2.erode(probe, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    edge = near & ~solid & (darkest.min(2) < 250)
    color[edge] = np.minimum(color[edge], darkest[edge])
    # Poussières isolées.
    count, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.05).astype(np.uint8), connectivity=8)
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] < DUST_PIXELS:
            alpha[labels == i] = 0
    premultiplied = np.dstack([color * alpha[..., None], alpha * 255])
    return Matte(np.clip(premultiplied + 0.5, 0, 255).astype(np.uint8), near, np.asarray(green, dtype=np.float32))
