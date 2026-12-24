"""The background of a thumbnail (#424): the drawing's decor and its character cut out with a white outline.

Nothing is drawn or paid for: the silhouette comes from the parallax of #422 (same cache). NumPy and OpenCV: imported
by the worker only. The title is laid on it by ``publishing/cover.py``. A missing model, a scene without a character
or a silhouette that cannot be trusted give the drawing as it is, with a French note: never a failure.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ...core.files import write_json_atomic
from ..images.layers.analysis import load_bgr
from ..images.layers.models import LAYERS_DIR
from ..images.visuals import scene_image
from ..publishing import cover
from .layer import Image
from .model import models_available
from .parallax import measure
from .recipes import decor_canvas

Mask = NDArray[np.uint8]
Floats = NDArray[np.float32]

WIDTH, HEIGHT = cover.WIDTH, cover.HEIGHT
#: White outline, in pixels of the final picture whatever the enlargement.
OUTLINE = 13
#: A silhouette over this part of the picture has no visible contour left. Not a test of « is this a character »: a
#: face in close-up covers 70 % of its drawing, a wrong cut-out of a landscape 53 % (#431).
MAX_AREA = 0.90
#: Style A: a block of the silhouette has its head in its top ``HEAD`` × its width (blocks under ``SPECK`` of the
#: picture are ignored); over ``HIDDEN`` of the upper title zone, the title goes down.
HEAD, SPECK, HIDDEN = 0.75, 0.02, 0.05
#: Top of the head in the close-ups, and how far down it may be pushed so that a cut body leaves the picture.
HEAD_Y = {"B": 690, "C": 300}
LOWEST_HEAD_Y = {"B": 900, "C": 560}
#: The close-up is at most twice the drawing, about this wide (a little more so that a cut body leaves the picture).
FRAME_WIDTH, MAX_WIDTH, MAX_SCALE = 1040, 1300, 2.0
BELOW = 100
#: A silhouette this close to a side of the drawing is cut by it; the mask is prolonged by ``PAD`` pixels there.
EDGE, PAD = 2, 8


class Framing(NamedTuple):
    scale: float
    top: float


def framing(box: tuple[int, int, int, int], style: str) -> Framing | None:
    """Scale and head position of a close-up of a silhouette ``box``; None when its bottom edge would show."""
    _, _, width, height = box
    scale = min(MAX_SCALE, max(1.0, FRAME_WIDTH / width))
    top, need = float(HEAD_Y[style]), HEIGHT + BELOW
    if top + height * scale < need:
        widest = max(scale, min(MAX_SCALE, MAX_WIDTH / width))
        scale = min(widest, (need - top) / height)
    if top + height * scale < need:
        top = min(float(LOWEST_HEAD_Y[style]), need - height * scale)
    return Framing(scale, top) if top + height * scale >= need - 0.5 else None


def _matrix(box: tuple[int, int, int, int], found: Framing) -> Floats:
    x, y, width, _ = box
    s = found.scale
    left = WIDTH / 2 - (x + width / 2) * s
    # A side the drawing cuts stays at the edge of the thumbnail or beyond: else a straight outlined cut would show.
    # Moving is always enough, since the close-up never shrinks the drawing.
    if x <= EDGE:
        left = min(left, 0.0)
    if x + width >= WIDTH - EDGE:
        left = max(left, WIDTH * (1 - s))
    return np.array([[s, 0, left], [0, s, found.top - y * s]], np.float32)


IDENTITY: Floats = np.array([[1, 0, 0], [0, 1, 0]], np.float32)


def stick(background: Image, picture: Image, mask: Mask, matrix: Floats, outline: bool = True) -> Image:
    """The character of ``picture``, moved by ``matrix``, over ``background``, with its white outline and shadow."""
    size = (WIDTH, HEIGHT)
    eroded = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))).astype(np.float32)
    # Softened after the move, so that the edge stays 1 px wide whatever the enlargement.
    # Prolonged on the sides, so that an edge of the drawing landing on the edge of the thumbnail gets no outline.
    wide = cv2.copyMakeBorder(eroded, 0, 0, PAD, PAD, cv2.BORDER_REPLICATE)
    shifted = matrix.copy()
    shifted[:, 2] -= matrix[:, 0] * PAD
    alpha = cv2.GaussianBlur(cv2.warpAffine(wide, shifted, size, flags=cv2.INTER_LINEAR), (0, 0), 1.0)
    moved = cv2.warpAffine(picture, matrix, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    out = background.astype(np.float32)
    if outline:
        # Measured after the enlargement, so that its width does not follow the zoom.
        away = cv2.distanceTransform((alpha <= 0.5).astype(np.uint8), cv2.DIST_L2, 5)
        ring = np.clip(OUTLINE + 0.5 - away, 0, 1).astype(np.float32)
        lower = cv2.warpAffine(ring, np.array([[1, 0, 0], [0, 1, 14]], np.float32), size)
        out *= 1 - 0.6 * cv2.GaussianBlur(lower, (0, 0), 22)[..., None]
        out = out * (1 - ring[..., None]) + 255 * ring[..., None]
    weight = np.clip(alpha, 0, 1)[..., None]
    return cast("Image", np.clip(out * (1 - weight) + moved.astype(np.float32) * weight, 0, 255).astype(np.uint8))


def darkened(fill: Image) -> Image:
    """The decor of style A: 55 % of the light, a little more colour, sharp."""
    hsv = cv2.cvtColor(fill, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.15, 0, 255)
    hsv[..., 2] *= 0.55
    return cast("Image", cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR))


def glow(fill: Image) -> Image:
    """The decor of the close-ups: blurred, brought to one brightness (night scenes too), lighter in the middle."""
    blurred = cv2.GaussianBlur(fill, (0, 0), 14)
    value = float(cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)[..., 2].mean())
    gain = float(np.clip(88 / max(value, 1.0), 0.5, 1.7))
    ys, xs = np.ogrid[0:HEIGHT, 0:WIDTH]
    radius = np.sqrt(((xs - 540) / 760) ** 2 + ((ys - 1000) / 1050) ** 2).astype(np.float32)
    factor = (1.25 - 0.75 * np.clip(radius, 0, 1)) * gain
    return cast("Image", np.clip(blurred * factor[..., None], 0, 235).astype(np.uint8))


def veil(picture: Image) -> Image:
    """Style C: the bottom gets darker over 300 px, from above the tallest title block, character included."""
    start = cover.BOTTOM_Y - cover.BLOCK - 260
    ramp = np.clip((np.arange(HEIGHT, dtype=np.float32) - start) / 300, 0, 1) * 0.6
    return cast("Image", (picture * (1 - ramp)[:, None, None]).astype(np.uint8))


def head_zone(mask: Mask) -> Mask:
    """Where the heads probably are: the top of each block of the silhouette (a standing person or a bust)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    heads = np.zeros_like(mask)
    for i in range(1, count):
        _, y, width, height, area = (int(v) for v in stats[i])
        if area < SPECK * mask.size:
            continue
        bottom = y + min(height, int(HEAD * width))
        heads[y:bottom][labels[y:bottom] == i] = 1
    return heads


def quiet_zone(mask: Mask) -> str:
    """Where the title of style A goes: at the top, unless it would cover a face there more than at the bottom.

    Counting the hidden pixels of the whole silhouette would put it on the eyes: the bottom of a bust is always
    fuller than its top. An estimate, not a face detection.
    """
    heads = head_zone(mask)
    top = float(heads[cover.TOP_Y : cover.TOP_Y + cover.BLOCK].mean())
    bottom = float(heads[cover.BOTTOM_Y - cover.BLOCK : cover.BOTTOM_Y].mean())
    return "bottom" if top > HIDDEN and top > bottom else "top"


def silhouette(picture: Image, characters: int, cache: Path) -> tuple[Any, str]:
    """What the parallax sees in ``picture``, or None with the French reason."""
    if not characters:
        return None, "Aucun personnage dans cette scène : titre seul, sans contour."
    if not models_available():
        return None, "Les outils de parallaxe ne sont pas installés : titre seul, sans contour."
    try:
        measured = measure(picture, cache)
    except Exception as e:  # a damaged model, not enough memory: the thumbnail is still made
        return None, f"Le détourage n'a pas pu se faire ({e}) : titre seul, sans contour."
    share = float(measured.mask.mean())
    if share == 0:
        return None, "Aucun personnage trouvé sur l'image : titre seul, sans contour."
    if share > MAX_AREA:
        return None, "Le détourage couvre presque toute l'image : titre seul, sans contour."
    return measured, ""


def make_background(
    picture: Image, characters: int, choices: cover.Choices, cache: Path
) -> tuple[Image, cover.Background]:
    """``picture`` is the drawing at 1080x1920."""
    measured, note = silhouette(picture, characters, cache)
    if measured is None:
        return picture, cover.Background(note=note)
    mask = measured.mask
    box = cast("tuple[int, int, int, int]", tuple(cv2.boundingRect(mask)))
    # B for one character, however wide: the face stays readable.
    style = choices.style or ("A" if characters >= 2 else "B")
    found = framing(box, style) if style != "A" else None
    if style != "A" and found is None:
        style, note = "A", "Le personnage est coupé dans le dessin : le gros plan n'est pas possible, scène entière."
    if found is None:
        image = stick(darkened(measured.fill), picture, mask, IDENTITY, choices.outline)
        zone = quiet_zone(mask)
    else:
        image = stick(glow(measured.fill), picture, mask, _matrix(box, found), choices.outline)
        zone = "top"
        if style == "C":
            image, zone = veil(image), "bottom"
    info = cover.Background.model_validate({"style": style, "zone": zone, "figure": True, "note": note})
    return image, info


def create(run_dir: Path, script: dict[str, Any], choices: cover.Choices) -> Path:
    """Make the background if its inputs changed, then lay the title: ``cover.png``. The caller holds the run lock."""
    scene = cover.scene_of(run_dir, script, choices)
    key = cover.background_key(run_dir, script, choices)
    if cover.read_background(run_dir, key) is None:
        drawing = scene_image(run_dir / "visuals", scene)
        assert drawing is not None  # checked by scene_of
        picture = decor_canvas(load_bgr(drawing), 1.0)
        image, info = make_background(
            picture, cover.characters_in(script, scene), choices, run_dir / "visuals" / LAYERS_DIR / "depth"
        )
        target, side = cover.background_files(run_dir, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        for old in target.parent.glob("base-*"):
            old.unlink()
        partial = target.with_name("base-new.png")
        if not cv2.imwrite(str(partial), image):
            raise ValueError("Le fond de la miniature n'a pas pu être écrit (disque plein ?).")
        partial.replace(target)
        write_json_atomic(side, info.model_dump(mode="json"))
    return cover.compose(run_dir, script, choices)
