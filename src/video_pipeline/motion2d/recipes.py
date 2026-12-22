"""The plan types of the 2D engine (#180, #296, #290): entrance, living set, living scene, presence.

A recipe is a function of the time: ``renderer(inputs)`` returns a function ``frame(i) -> BGR image``. Nothing here
draws at random, calls an API or depends on the order of the frames, so two renders give the same pixels. The
formulas and constants are the ones of the prototype that Louis validated (« claude/moteur-animation-algorithme »).

* **Entrance**: the subject slides in and is *in place on the trigger word*, with no bounce and no squash.
* **Living set** and **presence**: the decor alone, or one character that breathes and moves a little.
* **Living scene**: one picture holding the place *and* the characters. They never move; the place lives around the
  zones the person placed on them.

The first scene of a video (``SceneInputs.opening``) is played with the action under way from the first frame
(#191): the arrival starts in view, the character breathes and the cloth moves from the start.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from loguru import logger

from ..layers.analysis import alpha_mask, bbox
from ..layers.checks import matte_of
from . import layer as lay
from .ambience import RAIN_PROFILES, Rain, Snow, chimneys, dust_motes, glow, is_daytime, rain_intensity, smoke
from .beam import BEAM_WORDS, Beam, find_beams
from .curves import clamp01
from .foliage import Foliage, foliage_mask, has_foliage
from .layer import Image
from .lit import lit_frames
from .nature import Water, has_water, water_mask
from .sky import Birds, Clouds, cloud_mask, has_birds, has_clouds, sky_mask
from .table import CANVAS, FRAMINGS, box, cover, ground_line, subject_scale
from .underwater import Underwater, has_underwater
from .words import has_word

__all__ = ["Frame", "RenderRefused", "SceneInputs", "renderer"]

Frame = Callable[[int], Image]
TWO_PI = 2 * math.pi
#: The arrival lasts this long and ends on the trigger word.
ARRIVAL = 0.85
#: First scene: share of the arrival already done on the first frame, and how much stronger the breathing is.
OPEN_ARRIVAL = 0.30
OPEN_BREATH = 1.8


class RenderRefused(ValueError):
    """The drawings cannot be animated without damage: the message (French) says what to change."""


@dataclass
class SceneInputs:
    """Everything a recipe reads: the drawings by role (BGR on green, decor opaque), the marks, the timing."""

    recipe: str
    framing: str
    frames: int
    fps: int
    #: Seconds from the start of the scene at which the trigger word is heard (None: not found, the recipe guesses).
    trigger: float | None
    #: ``decor``, ``profile``, ``standing``, ``scene``.
    images: dict[str, Image]
    #: The decor description of the script (English): words such as « snow » switch the weather on.
    decor_text: str = ""
    child: bool = False
    #: -1: arrives from the right towards the left (the drawing's own direction); +1: mirrored.
    direction: int = -1
    #: The first scene of the video (#191): something of the subject already moves on the very first frame, so that
    #: the three first seconds do not start on a still picture. Only the first scene is concerned.
    opening: bool = False
    #: Zones to leave alone in a whole picture: ``(x, y, radius)``, x over the width, y and radius over the height.
    protect: list[tuple[float, float, float]] = field(default_factory=list)

    #: « Taille du personnage » chosen for the scene; ``height`` overrides the table (comparison sheet only).
    size: str | None = None
    height: float | None = None
    #: Where the source of a lit object is (relative x, y), from the mark of its drawing (#310).
    light: tuple[float, float] | None = None
    #: ``staging.ambience`` of the script: ``none``, ``snow``, ``dust`` or ``smoke`` (#380).
    ambience: str = "none"
    #: Filled by the recipe: what the person must know about this render, in French (never blocking).
    notes: list[str] = field(default_factory=list)

    @property
    def tm(self) -> float:
        """The trigger instant (a third of the scene when the word was not found)."""
        return self.trigger if self.trigger is not None else self.frames / self.fps / 3


# ---------------------------------------------------------------------------------------------------- the decor


#: Words of the decor for which chimneys are looked for.
SMOKE_WORDS = ("village", "roof", "chimney")
STILL_NOTE = (
    "Rien à animer dans ce décor : l'image reste fixe. Choisissez un autre type de plan, redessinez le décor, "
    "ou faites-en un clip IA."
)
NO_CHIMNEY_NOTE = (
    "Fumée demandée par le script, mais le moteur ne trouve pas de cheminée dans ce dessin : "
    "aucune fumée n'est ajoutée."
)

#: The protected disc is a little wider than the zone placed, with a soft edge (both as shares of its radius).
PROTECT_MARGIN, PROTECT_FEATHER = 1.15, 0.20


def _protection(picture: tuple[int, ...], circles: list[tuple[float, float, float]]) -> Image | None:
    """Weight (0-255) of the untouched picture, on the canvas, for the zones placed on a drawing."""
    if not circles:
        return None
    h, w = picture[:2]
    scale = cover((h, w), FRAMINGS["medium"].background)  # the placement of ``_decor_canvas`` for this plan
    x0, y0 = (round(w * scale) - CANVAS.width) // 2, (round(h * scale) - CANVAS.height) // 2
    yy, xx = np.mgrid[0 : CANVAS.height, 0 : CANVAS.width].astype(np.float32)
    out = np.zeros((CANVAS.height, CANVAS.width), np.float32)
    for x, y, r in circles:
        radius = max(1.0, r * h * scale)
        distance = np.hypot(xx - (x * w * scale - x0), yy - (y * h * scale - y0))
        edge = (radius * (PROTECT_MARGIN + PROTECT_FEATHER) - distance) / (radius * PROTECT_FEATHER)
        np.maximum(out, np.clip(edge, 0, 1), out=out)
    return np.asarray(np.round(out * 255), dtype=np.uint8)


def _decor_canvas(decor: Image, framing: str) -> Image:
    """The decor covering the canvas, enlarged beyond the frame by the table (42 % and blurred in a close-up)."""
    table = FRAMINGS[framing]
    scale = cover(decor.shape, table.background)
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    big = cv2.resize(decor, None, fx=scale, fy=scale, interpolation=interp)
    x0, y0 = (big.shape[1] - CANVAS.width) // 2, (big.shape[0] - CANVAS.height) // 2
    out = np.ascontiguousarray(big[y0 : y0 + CANVAS.height, x0 : x0 + CANVAS.width])
    if table.blur:
        out = np.asarray(cv2.GaussianBlur(out, (0, 0), table.blur), dtype=np.uint8)
    return np.asarray(out, dtype=np.uint8)


class Decor:
    """A decor that lives: lit windows that flicker, and, when asked, snow on three depths, smoke, dust in light.

    The weather is chosen from the script's ambience, from the words of the decor description (``snow``, ``dust``,
    a beam of light) and from what the picture shows (chimneys, the beam itself), never at random; every particle
    has a fixed seed.
    """

    def __init__(
        self,
        image: Image,
        text: str,
        smoke_allowed: bool,
        framing: str,
        keep: Image | None = None,
        calm: bool = False,
        ambience: str = "none",
    ) -> None:
        """``keep``: weight of the zones no effect may touch. ``calm``: only the effects that move no shape.

        ``ambience``: what the script asks for on top of the words of ``text`` (``none`` cancels nothing).
        """
        self.base = _decor_canvas(image, framing)
        self.keep = keep
        self.hole: Any = None if keep is None else keep > 0
        words = text.lower()
        self.glow = glow(self.base, 0.0 if is_daytime(words) else 1.0)
        self.snow: list[Snow] = []
        self.chimneys: list[tuple[float, float, float]] = []
        self.dust: Image | None = None
        self.water_area: Any = None
        # Under the water there is no surface, no sky, no tree and no bird: the whole picture ripples instead (#277).
        under = has_underwater(words)
        self.under = Underwater(self.base.shape[:2], self.base.shape[1] / 1080) if under and not calm else None
        outdoors = not under
        self.water = self._water(words) if outdoors and not calm else None
        self.foliage = self._foliage(words) if outdoors and not calm else None
        self.sky = sky_mask(self.base) if outdoors and (has_birds(words) or has_clouds(words)) else None
        if self.sky is not None and self.hole is not None:
            self.sky[self.hole] = 0
        self.birds = (
            Birds(self.sky, self.base.shape[:2], self.base.shape[1] / 1080)
            if self.sky is not None and has_birds(words) and not calm
            else None
        )
        self.clouds = self._clouds(words)
        # Rain does not wait for ``weather``: someone standing under a rainy sky with no rain would look wrong.
        strength = rain_intensity(words) if outdoors else None
        night = not is_daytime(words) and has_word(words, ("night", "dusk", "evening"))
        self.rain = [
            Rain(CANVAS, *profile, seed=21 + n, night=night)
            for n, profile in enumerate(RAIN_PROFILES[strength] if strength else ())
        ]
        asked_snow = ambience == "snow" and outdoors and strength is None
        if ("snow" in words or asked_snow) and not has_word(words, ("sleet",)):
            self.snow = [
                Snow(CANVAS, 70, 2.6, 70, -14, 11, 0.55, 2.0),
                Snow(CANVAS, 45, 4.2, 120, -22, 12, 0.8, 0.8),
                Snow(CANVAS, 18, 7.5, 210, -36, 13, 0.9, 3.0),
            ]
        if smoke_allowed and not calm and (ambience == "smoke" or any(w in words for w in SMOKE_WORDS)):
            self.chimneys = chimneys(np.asarray(cv2.cvtColor(self.base, cv2.COLOR_BGR2BGRA), dtype=np.uint8))
        self.smoke_missing = ambience == "smoke" and smoke_allowed and not calm and not self.chimneys
        self.beams: list[Beam] = []
        if outdoors and strength is None:  # neither under the water nor in the rain
            beam_asked = ambience == "dust" or has_word(words, BEAM_WORDS)
            if beam_asked:
                lit = [Beam(self.base, band, keep, seed=7 + n) for n, band in enumerate(find_beams(self.base))]
                self.beams = [beam for beam in lit if beam.mask.max() > 0.2]
            # A found beam carries its own dust; else the specks live where the picture is lit.
            if not self.beams and (beam_asked or "dust" in words):
                self.dust = _lit_zones(self.base)

    @property
    def moves(self) -> bool:
        """Whether anything of this decor moves (lit windows, snow, smoke, dust, water, trees, sky or seabed)."""
        return bool(
            self.glow.box is not None
            or self.snow
            or self.rain
            or self.chimneys
            or self.dust is not None
            or self.beams
            or self.water
            or self.foliage
            or self.birds
            or self.clouds
            or self.under
        )

    def _clouds(self, words: str) -> Clouds | None:
        """The clouds drawn in the sky of the picture, when the decor is outdoors (#277); none are ever added."""
        if self.sky is None or not has_clouds(words):
            return None
        found = cloud_mask(self.base, self.sky)
        return None if found is None else Clouds(self.base, self.sky, found, self.base.shape[1] / 1080)

    def _foliage(self, words: str) -> Foliage | None:
        """The trees, bushes and grass of the picture, when the description names vegetation (#277)."""
        if not has_foliage(words):
            return None
        exclude = self.water_area
        if self.hole is not None:
            exclude = np.where(self.hole, 255, 0 if exclude is None else exclude).astype(np.uint8)
        mask = foliage_mask(self.base, exclude)
        return None if mask is None else Foliage(mask, self.base.shape[1] / 1080)

    def _water(self, words: str) -> Water | None:
        """The sea, lake or river of the picture, when the description names water and the picture shows it (#273)."""
        if not has_water(words):
            return None
        mask = water_mask(self.base)
        if mask is None:
            return None
        if self.hole is not None:
            mask[self.hole] = 0
        self.water_area = mask
        light = (225, 240, 255) if is_daytime(words) else (190, 225, 255)  # BGR: white by day, warm cream at dusk
        return Water(mask, light, self.base.shape[1] / 1080)

    def frame(self, t: float) -> Image:
        out = self.glow(t)
        if self.under is not None:
            self.under.apply(out, t)
        if self.clouds is not None:
            self.clouds.apply(out, t)
        if self.water is not None:
            self.water.apply(out, t)
        if self.foliage is not None:
            self.foliage.apply(out, t)
        if self.birds is not None:
            self.birds.draw(out, t)
        for ray in self.beams:
            ray.apply(out, t)
        for s in self.snow:
            s.draw(out, t)
        for drops in self.rain:
            drops.draw(out, t)
        for n, (x, y, w) in enumerate(self.chimneys):
            puff = smoke(out.shape[:2], x, y, max(6.0, w), t, 0.17 * n)
            a = puff[..., 3:4].astype(np.uint16)
            out[:] = ((out.astype(np.uint16) * (255 - a) + puff[..., :3].astype(np.uint16) * 255 // 255) // 255).astype(
                np.uint8
            )
        if self.dust is not None:
            beam = np.asarray(self.dust, dtype=np.float32) / np.float32(255)
            specks = dust_motes(out.shape[:2], beam, t)
            out[:] = cv2.add(out, cv2.merge([np.asarray(specks * 0.9, dtype=np.uint8)] * 3))
        if self.keep is not None:
            self._restore(out)
        return out

    def _restore(self, out: Image) -> None:
        """Put the picture itself back over the protected zones: inside them, not a pixel has changed."""
        x, y, w, h = cv2.boundingRect(np.asarray(self.keep, dtype=np.uint8))
        if not w or not h:
            return
        area = (slice(y, y + h), slice(x, x + w))
        alpha = np.asarray(self.keep, dtype=np.uint16)[area][..., None]
        mixed = self.base[area].astype(np.uint16) * alpha + out[area].astype(np.uint16) * (255 - alpha)
        out[area] = ((mixed + 127) // 255).astype(np.uint8)


# ---------------------------------------------------------------------------------------------------- helpers


def _lit_zones(picture: Image) -> Image | None:
    """Where the picture is brighter than what surrounds it (a dim ray as well as a bright slit), or None."""
    size = (picture.shape[1] // 4, picture.shape[0] // 4)
    small = cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), size, interpolation=cv2.INTER_AREA)
    gray = np.asarray(small, np.float32)
    around = cv2.GaussianBlur(gray, (0, 0), 40)
    lit = np.asarray(cv2.GaussianBlur(np.clip((gray - around - 8) / 40, 0, 1), (0, 0), 6), np.float32)
    if float(lit.max()) < 0.15:
        return None
    full = cv2.resize(lit, (picture.shape[1], picture.shape[0]))
    return np.asarray(full * 255, dtype=np.uint8)


def _place(frame: Image, layer: Image, x: float, ground: float, scale: float, **kw: float) -> None:
    """Stand a premultiplied cut-out by its bottom middle on ``(x, ground)``."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    cut = lay.upscale(layer[top:bottom, left:right], scale, 0.15)
    h, w = cut.shape[:2]
    lay.put(frame, cut, lay.pose(x, ground, 1, kw.get("sy", 1.0), kw.get("rot", 0.0), w / 2, h, kw.get("shear", 0.0)))


def _shadow(frame: Image, x: float, ground: float, width: float) -> None:
    sh = lay.shadow(int(width), max(8, int(width * 0.13)), 0.35)
    lay.put(frame, sh, lay.pose(x, ground, 1, 1, 0, sh.shape[1] / 2, sh.shape[0] / 2))


#: The share of the height at which the shadow (0.3 of the width) was validated; it follows the character (#278).
SHADOW_HEIGHT = 0.45


def _subject(inputs: SceneInputs) -> tuple[Image, float, float, float]:
    """The subject's cut-out, its scale from the table, the ground line and the width of its shadow."""
    for role in ("profile", "standing"):
        if role in inputs.images:
            layer = matte_of(inputs.images[role])
            mask = alpha_mask(layer)
            scale = subject_scale(mask, inputs.framing, inputs.child, size=inputs.size, height=inputs.height)
            x0, y0, x1, y1 = box(mask)
            standing = FRAMINGS[inputs.framing].height is not None and (y1 - y0) >= 1.4 * (x1 - x0)
            share = (y1 - y0) * scale / CANVAS.height / SHADOW_HEIGHT if standing else 1.0
            return layer, scale, ground_line(inputs.framing), 0.3 * CANVAS.width * share
    raise RenderRefused("Pas de personnage à animer dans cette scène : refaites les calques (video-gen layers).")


# ---------------------------------------------------------------------------------------------------- recipes


def _tell(inputs: SceneInputs, decor: Decor, hint: str) -> None:
    """Note what a decor without a character cannot do: a still picture must never pass unnoticed (#380)."""
    if not decor.moves:
        inputs.notes.append(STILL_NOTE + hint)
    if decor.smoke_missing:
        inputs.notes.append(NO_CHIMNEY_NOTE)
    for note in inputs.notes:
        logger.warning(note)


def living_set(inputs: SceneInputs) -> Frame:
    """The decor alone: snow, smoke, flickering windows, dust and moving water, with nothing else."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, True, inputs.framing, ambience=inputs.ambience)
    _tell(inputs, decor, "")
    return lambda i: decor.frame(i / inputs.fps)


def living_scene(inputs: SceneInputs) -> Frame:
    """One picture with its characters (#290): the place lives, the protected zones do not change.

    Without a zone on a character, a colour could be taken for water or leaves and ripple: only the effects that
    deform nothing are kept (snow, dust, flickering lights, drifting clouds).
    """
    picture = inputs.images["scene"]
    keep = _protection(picture.shape, inputs.protect)
    if keep is None:
        logger.warning("Aucune zone protégée sur le personnage : eau, feuillage, oiseaux et fumée restent immobiles.")
    decor = Decor(picture, inputs.decor_text, True, "medium", keep=keep, calm=keep is None, ambience=inputs.ambience)
    hint = "" if keep is not None else " Protéger les personnages permet aussi d'animer l'eau et le feuillage."
    _tell(inputs, decor, hint)
    return lambda i: decor.frame(i / inputs.fps)


def presence(inputs: SceneInputs) -> Frame:
    """One character standing: it breathes, moves its head a little and its clothes move in the wind."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, False, inputs.framing, ambience=inputs.ambience)
    layer, scale, ground, shade = _subject(inputs)

    def frame(i: int) -> Image:
        t = i / inputs.fps
        out = decor.frame(t)
        gain = OPEN_BREATH if inputs.opening else 1.0
        breath = 1 + 0.008 * gain * math.sin(TWO_PI * 0.30 * t)
        _shadow(out, CANVAS.width / 2, ground, shade)
        _place(
            out, layer, CANVAS.width / 2, ground, scale,
            sy=breath, rot=0.6 * gain * math.sin(TWO_PI * 0.17 * t), shear=0.012 * gain * math.sin(TWO_PI * 0.45 * t),
        )  # fmt: skip
        return out

    return frame


def entrance(inputs: SceneInputs) -> Frame:
    """The subject slides in from the edge and stands in place *on the trigger word*; nothing bounces."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, True, inputs.framing, ambience=inputs.ambience)
    layer, scale, ground, shade = _subject(inputs)
    if inputs.direction > 0:
        layer = lay.mirror(layer)
    left, _top, right, _bottom = bbox(alpha_mask(layer))
    half = (right - left) * scale / 2
    tm = inputs.tm
    # First scene: the arrival starts on the first frame, already part of the way, and ends on the trigger word.
    duration = (tm if inputs.opening else min(ARRIVAL, tm)) if tm > 0 else 0.0
    final = CANVAS.width / 2
    start = CANVAS.width + half + 20 if inputs.direction < 0 else -half - 20

    def frame(i: int) -> Image:
        t = i / inputs.fps
        out = decor.frame(t)
        u = 1.0 if duration <= 0 else clamp01((t - (tm - duration)) / duration)
        if inputs.opening and duration > 0:
            u = OPEN_ARRIVAL + (1 - OPEN_ARRIVAL) * u
        x = final + (start - final) * (1 - math.sin(u * math.pi / 2))
        if u > 0:
            _shadow(out, x, ground, shade)
            _place(out, layer, x, ground, scale)
        return out

    return frame


def lit_object(inputs: SceneInputs) -> Frame:
    """One object lit from outside the picture: a flame and its dust, or a cloud and a vignette by day (#310)."""
    drawing = inputs.images["lit_object"]
    scale = cover(drawing.shape, 1.0)
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    big = cv2.resize(drawing, None, fx=scale, fy=scale, interpolation=interpolation)
    x, y = (big.shape[1] - CANVAS.width) // 2, (big.shape[0] - CANVAS.height) // 2
    picture = np.ascontiguousarray(big[y : y + CANVAS.height, x : x + CANVAS.width], dtype=np.uint8)
    return lit_frames(picture, inputs.light or (0.0, 0.25), inputs.decor_text, inputs.fps, inputs.frames)


RECIPES: dict[str, Callable[[SceneInputs], Frame]] = {
    "lit_object": lit_object,
    "entrance": entrance,
    "living_set": living_set,
    "living_scene": living_scene,
    "presence": presence,
}


def renderer(inputs: SceneInputs) -> Frame:
    """The frame function of the scene's recipe (``frame(i)`` is a BGR image of ``CANVAS`` size).

    Raises:
        RenderRefused: when a recipe cannot play the drawings.
        KeyError: for an unknown recipe.
    """
    return RECIPES[inputs.recipe](inputs)
