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
from ..scene2d_effects import EFFECT_IDS, normalize
from . import layer as lay
from .ambience import RAIN_PROFILES, Rain, Snow, chimneys, dust_motes, glow, is_daytime, rain_intensity, smoke
from .beam import BEAM_WORDS, Beam, find_beams
from .curves import clamp01
from .foliage import Foliage, foliage_mask, has_foliage
from .layer import Image
from .lit import breathing, cloud_shadow, dust, flame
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
    #: The effects ticked by hand (#381), None for the engine's own; and their strength, 1.0 = the engine's.
    chosen: tuple[str, ...] | None = None
    strength: float = 1.0
    #: Also find what every effect could do on the drawing, for the screen: ``seen`` = (automatic, unavailable).
    survey: bool = False
    seen: tuple[list[str], dict[str, str]] | None = None
    #: Filled by the recipe: what the person must know about this render, in French (never blocking).
    notes: list[str] = field(default_factory=list)

    @property
    def tm(self) -> float:
        """The trigger instant (a third of the scene when the word was not found)."""
        return self.trigger if self.trigger is not None else self.frames / self.fps / 3


# ---------------------------------------------------------------------------------------------------- the decor


#: Words of the decor for which chimneys are looked for.
SMOKE_WORDS = ("village", "roof", "chimney")
#: Snow on three depths: number, size, speed, wind, seed, opacity, blur.
SNOW_PROFILES = (
    (70, 2.6, 70, -14, 11, 0.55, 2.0),
    (45, 4.2, 120, -22, 12, 0.8, 0.8),
    (18, 7.5, 210, -36, 13, 0.9, 3.0),
)
#: Beyond this the vignette would swallow the picture.
VIGNETTE_MAX = 1.3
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
    """A decor that lives, with the effects of the registry (``scene2d_effects``, #381).

    Without a choice, the weather comes from the script's ambience, from the words of the decor description (``snow``,
    ``dust``, a beam of light) and from what the picture shows (chimneys, the beam itself), never at random. A ticked
    effect is looked for in the picture even when no word names it. Every particle has a fixed seed, and the order of
    drawing is the one of :meth:`frame`, whatever the order of the ticks.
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
        chosen: tuple[str, ...] | None = None,
        strength: float = 1.0,
        duration: float = 1.0,
        light: tuple[float, float] | None = None,
        lit: bool = False,
        survey: bool = False,
    ) -> None:
        """``keep``: weight of the zones no effect may touch. ``calm``: only the effects that move no shape.

        ``ambience``: what the script asks for on top of the words of ``text`` (``none`` cancels nothing).
        ``chosen``: the effects ticked by hand (None: the engine's own). ``lit``: a lit object, whose picture is
        already at the size of the video. ``survey``: also find what every effect could do, into :attr:`seen`.
        """
        self.base = image if lit else _decor_canvas(image, framing)
        self.keep = keep
        self.hole: Any = None if keep is None else keep > 0
        self.words = text.lower()
        self.calm, self.lit, self.chosen, self.strength = calm, lit, chosen, strength
        self.duration, self.light, self.smoke_allowed = duration, light, smoke_allowed
        self.scale = self.base.shape[1] / 1080
        self.underwater = has_underwater(self.words) and not lit
        self._found: dict[str, Any] = {}
        automatic = self._automatic(ambience)
        wanted = automatic if chosen is None else {i for i in chosen if self._missing(i) is None}
        self.seen: tuple[list[str], dict[str, str]] | None = None
        if survey:
            found = {i: self._missing(i) for i in EFFECT_IDS}
            self.seen = (normalize(automatic), {i: why for i, why in found.items() if why is not None})
        self._build(wanted, ambience)
        self.smoke_missing = (
            chosen is None and ambience == "smoke" and smoke_allowed and not calm and not lit and not self.chimneys
        )
        self._found = {}  # only the masks of the effects that are played stay in memory

    # ------------------------------------------------------------------------------------------- what is in the picture

    def _cached(self, name: str, find: Callable[[], Any]) -> Any:
        if name not in self._found:
            self._found[name] = find()
        return self._found[name]

    def _sky(self) -> Any:
        def find() -> Any:
            sky = sky_mask(self.base)
            if sky is not None and self.hole is not None:
                sky[self.hole] = 0
            return sky

        return self._cached("sky", find)

    def _cloud_mask(self) -> Any:
        sky = self._sky()
        return self._cached("clouds", lambda: None if sky is None else cloud_mask(self.base, sky))

    def _water_mask(self) -> Any:
        def find() -> Any:
            mask = water_mask(self.base)
            if mask is not None and self.hole is not None:
                mask[self.hole] = 0
            return mask

        return self._cached("water", find)

    def _foliage_mask(self, exclude: Any) -> Any:
        if self.hole is not None:
            exclude = np.where(self.hole, 255, 0 if exclude is None else exclude).astype(np.uint8)
        return self._cached("foliage", lambda: foliage_mask(self.base, exclude))

    def _chimneys(self) -> list[tuple[float, float, float]]:
        def find() -> Any:
            return chimneys(np.asarray(cv2.cvtColor(self.base, cv2.COLOR_BGR2BGRA), dtype=np.uint8))

        return list(self._cached("chimneys", find))

    def _beams(self) -> list[Beam]:
        def find() -> Any:
            lit = [Beam(self.base, band, self.keep, seed=7 + n) for n, band in enumerate(find_beams(self.base))]
            return [beam for beam in lit if beam.mask.max() > 0.2]

        return list(self._cached("beams", find))

    def _lit_places(self) -> Image | None:
        found: Image | None = self._cached("dust", lambda: _lit_zones(self.base))
        return found

    def _windows(self) -> bool:
        return bool(self._cached("windows", lambda: glow(self.base, 1.0).box is not None))

    # ---------------------------------------------------------------------------------------------------- the choice

    def _automatic(self, ambience: str) -> set[str]:
        """What the engine plays by itself on this picture."""
        words, outdoors = self.words, not self.underwater
        day = is_daytime(words)
        if self.lit:
            return {"cloud_shadow", "vignette"} if day else {"flicker", "dust"}
        out: set[str] = set()
        if not day and self._windows():
            out.add("windows")
        if outdoors and not self.calm and has_water(words) and self._water_mask() is not None:
            out.add("water")
        sways = outdoors and not self.calm and has_foliage(words)
        if sways and self._foliage_mask(self._water_mask() if "water" in out else None) is not None:
            out.add("foliage")
        if outdoors and has_birds(words) and not self.calm and self._sky() is not None:
            out.add("birds")
        if outdoors and has_clouds(words) and self._cloud_mask() is not None:
            out.add("clouds")
        # Rain does not wait for ``weather``: someone standing under a rainy sky with no rain would look wrong.
        rain = rain_intensity(words) if outdoors else None
        if rain:
            out.add("rain")
        asked_snow = ambience == "snow" and outdoors and rain is None
        if ("snow" in words or asked_snow) and not has_word(words, ("sleet",)):
            out.add("snow")
        smoke_asked = ambience == "smoke" or any(w in words for w in SMOKE_WORDS)
        if self.smoke_allowed and not self.calm and smoke_asked and self._chimneys():
            out.add("smoke")
        if outdoors and rain is None:  # neither under the water nor in the rain
            beam_asked = ambience == "dust" or has_word(words, BEAM_WORDS)
            if beam_asked and self._beams():
                out.add("beam")  # a found beam carries its own dust
            elif (beam_asked or "dust" in words) and self._lit_places() is not None:
                out.add("dust")
        return out

    def _missing(self, effect: str) -> str | None:
        """Why ``effect`` cannot be played on this picture (French), or None."""
        if effect in ("water", "foliage", "clouds", "birds", "beam") and self.underwater:
            return "Sous l'eau, cet effet n'existe pas."
        if effect in ("water", "foliage", "birds", "smoke") and self.calm:
            return "Protégez d'abord les personnages."
        if effect == "smoke":
            if not self.smoke_allowed:
                return "Pas de fumée derrière un personnage seul."
            return None if self._chimneys() else "Aucune cheminée trouvée dans le dessin."
        if effect == "beam":
            return None if self._beams() else "Aucun faisceau trouvé dans le dessin."
        if effect == "water":
            return None if self._water_mask() is not None else "Pas d'eau trouvée dans le dessin."
        if effect == "foliage":
            found = self._foliage_mask(self._water_mask())
            return None if found is not None else "Pas de feuillage trouvé dans le dessin."
        if effect in ("clouds", "birds"):
            if self._sky() is None:
                return "Pas de ciel trouvé dans le dessin."
            if effect == "clouds" and self._cloud_mask() is None:
                return "Pas de nuage trouvé dans le ciel."
        if effect == "windows" and not self._windows():
            return "Aucune fenêtre allumée trouvée dans le dessin."
        return None

    def _build(self, wanted: set[str], ambience: str) -> None:
        """Prepare the effects to play: nothing else is kept."""
        k, words, scale = self.strength, self.words, self.scale
        self.glow = glow(self.base, 1.0 if "windows" in wanted else 0.0)
        under = self.underwater and not self.calm
        self.under = Underwater(self.base.shape[:2], scale) if under else None
        self.water: Water | None = None
        if "water" in wanted:
            light = (225, 240, 255) if is_daytime(words) else (190, 225, 255)  # BGR: white by day, warm cream at dusk
            self.water = Water(self._water_mask(), light, scale, k)
        self.foliage: Foliage | None = None
        if "foliage" in wanted:
            # A ticked effect never sways the water, played or not; the engine's own only spares the water it moves.
            water = self._water_mask() if self.chosen is not None or "water" in wanted else None
            self.foliage = Foliage(self._foliage_mask(water), scale, k)
        self.birds: Birds | None = None
        if "birds" in wanted:
            self.birds = Birds(self._sky(), self.base.shape[:2], scale, count=max(1, round(4 * k)))
        self.clouds: Clouds | None = None
        if "clouds" in wanted:
            self.clouds = Clouds(self.base, self._sky(), self._cloud_mask(), scale)
            self.clouds.speed *= k
        #: Lights that redraw the whole picture, applied in this order.
        self.lights: list[Callable[[Image, float], Image]] = []
        if "cloud_shadow" in wanted:
            self.lights.append(_scaled(cloud_shadow(self.duration), k))
        if "vignette" in wanted:
            self.lights.append(_scaled(breathing(self.base, self.duration), min(k, VIGNETTE_MAX)))
        if "flicker" in wanted:
            self.lights.append(_scaled(flame(self.base, self.light or _brightest(self.base)), k))
        self.beams = self._beams() if "beam" in wanted else []
        shown = min(1.0, 0.5 + 0.5 * k)  # a light snow or rain is also a little fainter
        self.snow = [
            Snow(CANVAS, max(1, round(n * k)), size, speed, wind, seed, op * shown, blur)
            for n, size, speed, wind, seed, op, blur in (SNOW_PROFILES if "snow" in wanted else ())
        ]
        night = not is_daytime(words) and has_word(words, ("night", "dusk", "evening"))
        profiles = RAIN_PROFILES[rain_intensity(words) or "medium"] if "rain" in wanted else ()
        self.rain = [
            Rain(CANVAS, max(1, round(n * k)), width, length, speed, wind, op * shown, blur, seed=21 + i, night=night)
            for i, (n, width, length, speed, wind, op, blur) in enumerate(profiles)
        ]
        self.chimneys = self._chimneys() if "smoke" in wanted else []
        self.dust: Image | None = None
        self.specks: Callable[[Image, float], Image] | None = None
        if "dust" in wanted:
            zones = None if self.lit else self._lit_places()
            if zones is not None:
                self.dust = zones
            else:
                self.specks = dust(self.light or _brightest(self.base), k)

    # ------------------------------------------------------------------------------------------------------ playing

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
            or self.lights
            or self.specks
        )

    def frame(self, t: float) -> Image:
        out = self.glow(t)
        if self.strength != 1.0 and self.glow.box is not None:
            out = _mix(self.base, out, self.strength)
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
        for light in self.lights:
            out = light(out, t)
        for ray in self.beams:
            before = out.copy() if self.strength != 1.0 else None
            ray.apply(out, t)
            if before is not None:
                out = _mix(before, out, self.strength)
        for s in self.snow:
            s.draw(out, t)
        for drops in self.rain:
            drops.draw(out, t)
        before = out.copy() if self.chimneys and self.strength != 1.0 else None
        for n, (x, y, w) in enumerate(self.chimneys):
            puff = smoke(out.shape[:2], x, y, max(6.0, w), t, 0.17 * n)
            a = puff[..., 3:4].astype(np.uint16)
            out[:] = ((out.astype(np.uint16) * (255 - a) + puff[..., :3].astype(np.uint16) * 255 // 255) // 255).astype(
                np.uint8
            )
        if before is not None:
            out = _mix(before, out, self.strength)
        if self.specks is not None:
            out = self.specks(out, t)
        if self.dust is not None:
            beam = np.asarray(self.dust, dtype=np.float32) / np.float32(255)
            specks = dust_motes(out.shape[:2], beam, t, count=max(1, round(280 * self.strength)))
            if self.strength < 1.0:
                specks = np.asarray(cv2.convertScaleAbs(specks, alpha=self.strength), dtype=np.uint8)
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


def _mix(before: Image, after: Image, strength: float) -> Image:
    """``after`` taken back towards ``before`` or pushed further from it (saturating)."""
    return np.asarray(cv2.addWeighted(after, strength, before, 1.0 - strength, 0), dtype=np.uint8)


def _scaled(effect: Callable[[Image, float], Image], strength: float) -> Callable[[Image, float], Image]:
    if strength == 1.0:
        return effect
    return lambda frame, t: _mix(frame, effect(frame, t), strength)


def _brightest(picture: Image) -> tuple[float, float]:
    """The centre of the brightest zone, as shares of the picture: the light of a picture without a mark."""
    size = (picture.shape[1] // 8, picture.shape[0] // 8)
    small = cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), size, interpolation=cv2.INTER_AREA)
    _low, _high, _from, (x, y) = cv2.minMaxLoc(cv2.GaussianBlur(small, (0, 0), 6))
    return x / size[0], y / size[1]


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
    if not decor.moves and inputs.chosen != ():  # no effect at all is a choice, not a problem
        inputs.notes.append(STILL_NOTE + hint)
    if decor.smoke_missing:
        inputs.notes.append(NO_CHIMNEY_NOTE)
    for note in inputs.notes:
        logger.warning(note)


def _decor(inputs: SceneInputs, image: Image, smoke_allowed: bool, framing: str, **kw: Any) -> Decor:
    """The decor of a scene with its timing, its ambience and the effects ticked for it."""
    decor = Decor(
        image, inputs.decor_text, smoke_allowed, framing, ambience=inputs.ambience, chosen=inputs.chosen,
        strength=inputs.strength, duration=inputs.frames / inputs.fps, survey=inputs.survey, **kw,
    )  # fmt: skip
    inputs.seen = decor.seen
    return decor


def living_set(inputs: SceneInputs) -> Frame:
    """The decor alone: snow, smoke, flickering windows, dust and moving water, with nothing else."""
    decor = _decor(inputs, inputs.images["decor"], True, inputs.framing, light=inputs.light)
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
    decor = _decor(inputs, picture, True, "medium", keep=keep, calm=keep is None, light=inputs.light)
    hint = "" if keep is not None else " Protéger les personnages permet aussi d'animer l'eau et le feuillage."
    _tell(inputs, decor, hint)
    return lambda i: decor.frame(i / inputs.fps)


def presence(inputs: SceneInputs) -> Frame:
    """One character standing: it breathes, moves its head a little and its clothes move in the wind."""
    decor = _decor(inputs, inputs.images["decor"], False, inputs.framing)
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
    decor = _decor(inputs, inputs.images["decor"], True, inputs.framing)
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
    decor = _decor(inputs, picture, True, "medium", light=inputs.light or (0.0, 0.25), lit=True)
    return lambda i: decor.frame(i / inputs.fps)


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
