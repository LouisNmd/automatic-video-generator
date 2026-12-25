"""The plan types of the 2D engine (#180, #290, #310, #382): living set, living scene, lit character, lit object.

A recipe is a function of the time: ``renderer(inputs)`` returns a function ``frame(i) -> BGR image``. Nothing here
draws at random, calls an API or depends on the order of the frames, so two renders give the same pixels. The
formulas and constants are the ones of the prototype that Louis validated (« claude/moteur-animation-algorithme »).

The drawing is never cut out nor moved: only the light and the place live.

* **Living set**: a place with no character.
* **Living scene**: one picture holding the place *and* the characters. They never move; the place lives around the
  zones the person placed on them.
* **Lit character** and **lit object**: one picture lit from one side, and a light that lives.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from loguru import logger

from .ambience import RAIN_PROFILES, Rain, Snow, dust_motes, glow, is_daytime, names_a_lamp, rain_intensity
from .beam import BEAM_WORDS, Band, Beam, find_beams
from .candles import Candles, Flame, find_flames
from .drawn_smoke import DrawnSmoke
from .flame_glow import FlameGlow
from .foliage import Foliage, foliage_mask, has_foliage
from .lamp_smoke import LampSmoke, find_lamp_smoke
from .layer import Image
from .lit import breathing, cloud_shadow, dust
from .nature import Water, has_water, water_mask
from .scene2d_effects import EFFECT_IDS, BeamShape, normalize
from .sky import Birds, Clouds, cloud_mask, has_birds, has_clouds
from .skyfind import find_sky
from .table import BACKGROUND, CANVAS, cover
from .underwater import Underwater, has_underwater
from .words import has_word

__all__ = ["Frame", "RenderRefused", "SceneInputs", "renderer"]

Frame = Callable[[int], Image]


class RenderRefused(ValueError):
    """The drawings cannot be animated without damage: the message (French) says what to change."""


@dataclass
class SceneInputs:
    """Everything a recipe reads: the drawing by role (BGR), the marks, the length of the scene."""

    recipe: str
    frames: int
    fps: int
    #: ``decor``, ``scene``, ``lit_character``, ``lit_object``.
    images: dict[str, Image]
    #: The decor description of the script (English): words such as « snow » switch the weather on.
    decor_text: str = ""
    #: Zones to leave alone in a whole picture: ``(x, y, radius)``, x over the width, y and radius over the height.
    protect: list[tuple[float, float, float]] = field(default_factory=list)

    #: Where the source of a lit picture is (relative x, y), from the mark of its drawing (#310).
    light: tuple[float, float] | None = None
    #: ``staging.ambience`` of the script: ``none``, ``snow``, ``dust`` or ``smoke`` (#380).
    ambience: str = "none"
    #: The effects ticked by hand (#381), None for the engine's own; and their strength, 1.0 = the engine's.
    chosen: tuple[str, ...] | None = None
    strength: float = 1.0
    #: Also find what every effect could do on the drawing, for the screen: ``seen`` = (automatic, unavailable).
    survey: bool = False
    seen: tuple[list[str], dict[str, str]] | None = None
    #: A beam placed by hand (#401): source, arrival and half width, in shares of the drawing.
    beam: tuple[float, float, float, float, float] | None = None
    #: With ``survey``: the beams that would be played, for the screen.
    beam_shapes: list[BeamShape] | None = None
    #: Filled by the recipe: what the person must know about this render, in French (never blocking).
    notes: list[str] = field(default_factory=list)
    #: The depth map of a picture for « Lueur de la flamme » (#474), given by the worker; None without one.
    depth_of: Callable[[Image], Any] | None = None


# ---------------------------------------------------------------------------------------------------- the decor


#: Words of the decor for which the drawn smoke moves by itself.
SMOKE_WORDS = ("village", "roof", "chimney", "smoke")
#: Snow on three depths: number, size, speed, wind, seed, opacity, blur.
SNOW_PROFILES = (
    (70, 2.6, 70, -14, 11, 0.55, 2.0),
    (45, 4.2, 120, -22, 12, 0.8, 0.8),
    (18, 7.5, 210, -36, 13, 0.9, 3.0),
)
#: Beyond this the vignette would swallow the picture.
VIGNETTE_MAX = 1.3
#: Specks in the lit zones of a picture at 100 %, and their pace (#398: seen, yet light).
ZONE_DUST_COUNT, ZONE_DUST_PACE = 410, 2.5
STILL_NOTE = (
    "Rien à animer dans ce décor : l'image reste fixe. Choisissez un autre type de plan, redessinez le décor, "
    "ou faites-en un clip IA."
)
NO_SMOKE_NOTE = "Fumée demandée par le script, mais aucune fumée n'est trouvée dans le dessin : rien n'est ajouté."

#: The protected disc is a little wider than the zone placed, with a soft edge (both as shares of its radius).
PROTECT_MARGIN, PROTECT_FEATHER = 1.15, 0.20


def _protection(picture: tuple[int, ...], circles: list[tuple[float, float, float]]) -> Image | None:
    """Weight (0-255) of the untouched picture, on the canvas, for the zones placed on a drawing."""
    if not circles:
        return None
    h, w = picture[:2]
    scale = cover((h, w), BACKGROUND)  # the placement of ``_decor_canvas``
    x0, y0 = (round(w * scale) - CANVAS.width) // 2, (round(h * scale) - CANVAS.height) // 2
    yy, xx = np.mgrid[0 : CANVAS.height, 0 : CANVAS.width].astype(np.float32)
    out = np.zeros((CANVAS.height, CANVAS.width), np.float32)
    for x, y, r in circles:
        radius = max(1.0, r * h * scale)
        distance = np.hypot(xx - (x * w * scale - x0), yy - (y * h * scale - y0))
        edge = (radius * (PROTECT_MARGIN + PROTECT_FEATHER) - distance) / (radius * PROTECT_FEATHER)
        np.maximum(out, np.clip(edge, 0, 1), out=out)
    return np.asarray(np.round(out * 255), dtype=np.uint8)


def decor_canvas(decor: Image, zoom: float = BACKGROUND) -> Image:
    """The drawing covering the canvas, enlarged by ``zoom``."""
    scale = cover(decor.shape, zoom)
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    big = cv2.resize(decor, None, fx=scale, fy=scale, interpolation=interp)
    x0, y0 = (big.shape[1] - CANVAS.width) // 2, (big.shape[0] - CANVAS.height) // 2
    return np.asarray(np.ascontiguousarray(big[y0 : y0 + CANVAS.height, x0 : x0 + CANVAS.width]), dtype=np.uint8)


class Decor:
    """A decor that lives, with the effects of the registry (``scene2d_effects``, #381).

    Without a choice, the weather comes from the script's ambience, from the words of the decor description (``snow``,
    ``dust``, a beam of light) and from what the picture shows (its sky, a drawn smoke, a beam), never at random.
    A ticked effect is looked for in the picture even when no word names it. Every particle has a fixed seed, and
    the order of drawing is the one of :meth:`frame`, whatever the order of the ticks.
    """

    def __init__(
        self,
        image: Image,
        text: str,
        keep: Image | None = None,
        calm: bool = False,
        ambience: str = "none",
        chosen: tuple[str, ...] | None = None,
        strength: float = 1.0,
        duration: float = 1.0,
        light: tuple[float, float] | None = None,
        lit: bool = False,
        survey: bool = False,
        placed: Band | None = None,
        depth_of: Callable[[Image], Any] | None = None,
    ) -> None:
        """``keep``: weight of the zones no effect may touch. ``calm``: only the effects that move no shape.

        ``ambience``: what the script asks for on top of the words of ``text`` (``none`` cancels nothing).
        ``chosen``: the effects ticked by hand (None: the engine's own). ``lit``: a picture lit from one side, which
        is not enlarged. ``survey``: also find what every effect could do, into :attr:`seen`.
        """
        self.base = image if lit else decor_canvas(image)
        self.keep = keep
        self.hole: Any = None if keep is None else keep > 0
        self.words = text.lower()
        self.calm, self.lit, self.chosen, self.strength = calm, lit, chosen, strength
        self.duration, self.light = duration, light
        self.placed = placed
        self.depth_of = depth_of
        self.scale = self.base.shape[1] / 1080
        self.underwater = has_underwater(self.words) and not lit
        self._found: dict[str, Any] = {}
        automatic = self._automatic(ambience)
        wanted = automatic if chosen is None else {i for i in chosen if self._missing(i) is None}
        self.seen: tuple[list[str], dict[str, str]] | None = None
        self.shapes: list[Band] = []
        if survey:
            self.shapes = [beam.band for beam in self._beams()] if not self.underwater else []
            found = {i: self._missing(i) for i in EFFECT_IDS}
            self.seen = (normalize(automatic), {i: why for i, why in found.items() if why is not None})
        self._build(wanted, ambience)
        self.smoke_missing = chosen is None and ambience == "smoke" and self.smoke is None and not self.lamp_smokes
        self._found = {}  # only the masks of the effects that are played stay in memory

    # ------------------------------------------------------------------------------------------- what is in the picture

    def _cached(self, name: str, find: Callable[[], Any]) -> Any:
        if name not in self._found:
            self._found[name] = find()
        return self._found[name]

    def _found_sky(self) -> Any:
        def find() -> Any:
            sky = find_sky(self.base, self.words)
            if sky is not None and self.hole is not None:
                for mask in (sky.mask, sky.clouds, sky.smoke):
                    if mask is not None:
                        mask[self.hole] = 0
            return sky

        return self._cached("sky", find)

    def _sky(self) -> Any:
        sky = self._found_sky()
        return None if sky is None else sky.mask

    def _smoke_mask(self) -> Any:
        sky = self._found_sky()
        return None if sky is None or self.underwater or sky.smoke is None or not sky.smoke.any() else sky.smoke

    def _lamp_smokes(self) -> list[LampSmoke]:
        """The smoke drawn above the oil lamps (#473)."""

        def find() -> list[LampSmoke]:
            if self.underwater:
                return []
            keep = None if self.keep is None else np.asarray(self.keep, dtype=np.uint8)
            found = (find_lamp_smoke(self.base, f, self.strength, keep) for f in self._flames() if f.glass)
            return [smoke for smoke in found if smoke is not None]

        return list(self._cached("lamp_smoke", find))

    def _cloud_mask(self) -> Any:
        def find() -> Any:
            sky = self._found_sky()
            if sky is None:
                return None
            if sky.window:
                return sky.clouds
            clouds = cloud_mask(self.base, sky.mask)
            if clouds is not None and sky.smoke is not None:
                clouds[cv2.dilate(sky.smoke, np.ones((9, 9), np.uint8)) > 0] = 0  # smoke is not a cloud
            return clouds if clouds is None or clouds.any() else None

        return self._cached("clouds", find)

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

    def _beams(self) -> list[Beam]:
        def find() -> Any:
            if self.placed is not None:  # placed by hand: the only one, however faint the picture is there
                return [Beam(self.base, self.placed, self.keep, strength=self.strength)]
            lit = [
                Beam(self.base, band, self.keep, seed=7 + n, strength=self.strength)
                for n, band in enumerate(find_beams(self.base))
            ]
            return [beam for beam in lit if beam.mask.max() > 0.2]

        return list(self._cached("beams", find))

    def _flames(self) -> list[Flame]:
        found: list[Flame] = self._cached("candles", lambda: find_flames(self.base))
        return found

    def _flame_points(self, glass_only: bool = False) -> list[tuple[int, int]]:
        flames = [f for f in self._flames() if f.glass or not glass_only]
        return [(f.x + f.w // 2, f.y + f.h // 2) for f in flames]

    def _lit_places(self) -> Image | None:
        found: Image | None = self._cached("dust", lambda: _lit_zones(self.base))
        return found

    def _windows(self) -> bool:
        lamps = self._flame_points(glass_only=True)  # a lamp with its flame in sight is played by the candles
        return bool(self._cached("windows", lambda: glow(self.base, 1.0, lamps).box is not None))

    def _lamp_shows(self, candles: bool) -> bool:
        """In a lit plan, a drawn lamp or window lives by itself only when the decor names it and it is found (#468):
        an orange sleeve with no lamp named stays still. A flame already played as a candle is not played twice."""
        if not names_a_lamp(self.words):
            return False
        return glow(self.base, 1.0, self._flame_points() if candles else []).box is not None

    # ---------------------------------------------------------------------------------------------------- the choice

    def _automatic(self, ambience: str) -> set[str]:
        """What the engine plays by itself on this picture."""
        words, outdoors = self.words, not self.underwater
        day = is_daytime(words)
        window = self._window_life()
        if outdoors and self._flames():  # a tiny shape moves, by day or night and with no zone placed
            window.add("candles")
        if outdoors and not day and self._flames():  # the light starts from a found flame, never a supposed one
            window.add("flame_glow")
        if self._lamp_smokes():  # it moves as soon as it is found, like the flame under it
            window.add("smoke")
        if self.lit:
            lit = {"cloud_shadow", "vignette"} if day else {"dust"}
            if outdoors and self._lamp_shows("candles" in window):
                lit.add("windows")
            if self.placed is not None and not self.underwater:
                lit.add("beam")
            smoke = {"smoke"} if self._smoke_asked(ambience) and self._smoke_mask() is not None else set()
            return lit | window | smoke
        out: set[str] = set(window)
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
        if self._smoke_asked(ambience) and self._smoke_mask() is not None:  # only the sky moves: allowed when calm
            out.add("smoke")
        if outdoors and self.placed is not None:
            out.add("beam")
        elif outdoors and rain is None:  # neither under the water nor in the rain
            beam_asked = ambience == "dust" or has_word(words, BEAM_WORDS)
            if beam_asked and self._beams():
                out.add("beam")  # a found beam carries its own dust
            elif (beam_asked or "dust" in words) and self._lit_places() is not None:
                out.add("dust")
        return out

    def _window_life(self) -> set[str]:
        """The clouds and the drawn smoke of a sky seen through a window play by themselves, in every plan (#402):
        only the sky moves."""
        sky = None if self.underwater else self._found_sky()
        if sky is None or not sky.window:
            return set()
        found = {"clouds": self._cloud_mask(), "smoke": self._smoke_mask()}
        return {effect for effect, mask in found.items() if mask is not None}

    def _smoke_asked(self, ambience: str) -> bool:
        return ambience == "smoke" or any(w in self.words for w in SMOKE_WORDS)

    def _missing(self, effect: str) -> str | None:
        """Why ``effect`` cannot be played on this picture (French), or None."""
        if effect in ("water", "foliage", "clouds", "birds", "beam", "smoke") and self.underwater:
            return "Sous l'eau, cet effet n'existe pas."
        if effect in ("water", "foliage", "birds") and self.calm:
            return "Protégez d'abord les personnages."
        if effect in ("candles", "flame_glow"):
            if self.underwater:
                return "Sous l'eau, cet effet n'existe pas."
            return None if self._flames() else "Aucune flamme trouvée dans le dessin."
        if effect == "smoke":
            found_smoke = self._smoke_mask() is not None or self._lamp_smokes()
            return None if found_smoke else "Aucune fumée trouvée dans le dessin."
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
            return "Aucune lampe ni fenêtre allumée trouvée dans le dessin."
        return None

    def _build(self, wanted: set[str], ambience: str) -> None:
        """Prepare the effects to play: nothing else is kept."""
        k, words, scale = self.strength, self.words, self.scale
        played = self._flame_points(glass_only=not self.lit) if "candles" in wanted else []
        self.glow = glow(self.base, 1.0 if "windows" in wanted else 0.0, played)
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
        self.smoke: DrawnSmoke | None = None
        behind = self.base
        self.lamp_smokes = self._lamp_smokes() if "smoke" in wanted else []
        if "smoke" in wanted and self._smoke_mask() is not None:
            self.smoke = DrawnSmoke(self.base, self._sky(), self._smoke_mask(), scale, k)
            behind = self.base.copy()
            self.smoke.clean(behind)  # the clouds pass where the smoke was drawn
        self.candles: Candles | None = None
        if "candles" in wanted:
            self.candles = Candles(self.base, self._flames(), k)
        self.clouds: Clouds | None = None
        if "clouds" in wanted:
            self.clouds = Clouds(behind, self._sky(), self._cloud_mask(), scale)
            self.clouds.speed *= k
        #: Lights that redraw the whole picture, applied in this order.
        self.lights: list[Callable[[Image, float], Image]] = []
        if "cloud_shadow" in wanted:
            self.lights.append(_scaled(cloud_shadow(self.duration), k))
        if "vignette" in wanted:
            self.lights.append(_scaled(breathing(self.base, self.duration), min(k, VIGNETTE_MAX)))
        self.flame_glow: FlameGlow | None = None
        if "flame_glow" in wanted:
            depth = None if self.depth_of is None else self.depth_of(self.base)
            self.flame_glow = FlameGlow(self.base, self._flames(), depth, k)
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
            or self.smoke
            or self.lamp_smokes
            or self.dust is not None
            or self.beams
            or self.candles
            or self.flame_glow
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
        if self.smoke is not None:
            self.smoke.clean(out)
        for thread in self.lamp_smokes:
            thread.clean(out)
        for ray in self.beams:
            ray.clean(out)
        if self.candles is not None:
            self.candles.clean(out)
        if self.clouds is not None:
            self.clouds.apply(out, t)
        if self.smoke is not None:
            self.smoke.draw(out, t)
        for thread in self.lamp_smokes:
            thread.draw(out, t)
        if self.water is not None:
            self.water.apply(out, t)
        if self.foliage is not None:
            self.foliage.apply(out, t)
        if self.birds is not None:
            self.birds.draw(out, t)
        for light in self.lights:
            out = light(out, t)
        if self.flame_glow is not None:  # after what was drawn is erased, before the flames are drawn again
            self.flame_glow.apply(out, t)
        for ray in self.beams:
            ray.apply(out, t)
        if self.candles is not None:
            self.candles.apply(out, t)
        for s in self.snow:
            s.draw(out, t)
        for drops in self.rain:
            drops.draw(out, t)
        if self.specks is not None:
            out = self.specks(out, t)
        if self.dust is not None:
            beam = np.asarray(self.dust, dtype=np.float32) / np.float32(255)
            count = max(1, round(ZONE_DUST_COUNT * self.strength))
            specks = dust_motes(out.shape[:2], beam, t * ZONE_DUST_PACE, count=count)
            if self.strength < 1.0:
                specks = np.asarray(cv2.convertScaleAbs(specks, alpha=self.strength), dtype=np.uint8)
            out[:] = cv2.add(out, cv2.merge([np.asarray(specks * 0.9, dtype=np.uint8)] * 3))
        if self.keep is not None:
            self._restore(out, t)
        return out

    def _restore(self, out: Image, t: float) -> None:
        """Put the picture itself back over the protected zones: inside them, nothing is deformed. Only the light of
        a flame still falls there (#474), else the zone would show as a disc without light."""
        x, y, w, h = cv2.boundingRect(np.asarray(self.keep, dtype=np.uint8))
        if not w or not h:
            return
        area = (slice(y, y + h), slice(x, x + w))
        alpha = np.asarray(self.keep, dtype=np.uint16)[area][..., None]
        picture = self.base
        if self.flame_glow is not None:
            picture = self.base.copy()
            self.flame_glow.apply(picture, t)
        mixed = picture[area].astype(np.uint16) * alpha + out[area].astype(np.uint16) * (255 - alpha)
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


# ---------------------------------------------------------------------------------------------------- recipes


def _tell(inputs: SceneInputs, decor: Decor, hint: str) -> None:
    """Note what a decor without a character cannot do: a still picture must never pass unnoticed (#380)."""
    if not decor.moves and inputs.chosen != ():  # no effect at all is a choice, not a problem
        inputs.notes.append(STILL_NOTE + hint)
    if decor.smoke_missing:
        inputs.notes.append(NO_SMOKE_NOTE)
    for note in inputs.notes:
        logger.warning(note)


def _canvas_of(shape: tuple[int, ...], zoom: float) -> tuple[float, float, float]:
    """``(scale, x0, y0)``: a point of the drawing is at ``point * scale - (x0, y0)`` on the canvas."""
    scale = cover(shape, zoom)
    return scale, (round(shape[1] * scale) - CANVAS.width) // 2, (round(shape[0] * scale) - CANVAS.height) // 2


def _placed_band(beam: tuple[float, float, float, float, float], shape: tuple[int, ...], zoom: float) -> Band:
    scale, x0, y0 = _canvas_of(shape, zoom)
    h, w = shape[:2]
    ax, ay = beam[0] * w * scale - x0, beam[1] * h * scale - y0
    bx, by = beam[2] * w * scale - x0, beam[3] * h * scale - y0
    length = max(1.0, float(np.hypot(bx - ax, by - ay)))
    angle = float(np.degrees(np.arctan2(ay - by, bx - ax)))
    half = beam[4] * w * scale
    return Band((ax + bx) / 2, (ay + by) / 2, angle, half, -length / 2, length / 2, 0.0, placed=True)


def _shape_of(band: Band, shape: tuple[int, ...], zoom: float) -> BeamShape:
    """``band`` (canvas pixels) on the drawing; a found beam goes down the picture, a placed one as clicked."""
    scale, x0, y0 = _canvas_of(shape, zoom)
    h, w = shape[:2]
    ux, uy = float(np.cos(np.radians(band.angle))), -float(np.sin(np.radians(band.angle)))
    ends = [(band.x + ux * s, band.y + uy * s) for s in (band.start, band.end)]
    if not band.placed:
        ends.sort(key=lambda point: point[1])
    (ax, ay), (bx, by) = [((x + x0) / (w * scale), (y + y0) / (h * scale)) for x, y in ends]
    return BeamShape(
        x1=round(ax, 4), y1=round(ay, 4), x2=round(bx, 4), y2=round(by, 4), half=round(band.half / (w * scale), 4)
    )


def _decor(
    inputs: SceneInputs, image: Image, drawing: tuple[int, ...] | None = None, zoom: float = BACKGROUND, **kw: Any
) -> Decor:
    """The decor of a scene with its timing, its ambience and the effects ticked for it."""
    shape = image.shape if drawing is None else drawing
    placed = None if inputs.beam is None else _placed_band(inputs.beam, shape, zoom)
    decor = Decor(
        image, inputs.decor_text, ambience=inputs.ambience, chosen=inputs.chosen,
        strength=inputs.strength, duration=inputs.frames / inputs.fps, survey=inputs.survey, placed=placed,
        depth_of=inputs.depth_of, **kw,
    )  # fmt: skip
    inputs.seen = decor.seen
    if decor.seen is not None:
        inputs.beam_shapes = [_shape_of(band, shape, zoom) for band in decor.shapes]
    return decor


def living_set(inputs: SceneInputs) -> Frame:
    """The decor alone: snow, drawn smoke, flickering windows, dust and moving water, with nothing else."""
    decor = _decor(inputs, inputs.images["decor"], light=inputs.light)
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
    decor = _decor(inputs, picture, keep=keep, calm=keep is None, light=inputs.light)
    hint = "" if keep is not None else " Protéger les personnages permet aussi d'animer l'eau et le feuillage."
    _tell(inputs, decor, hint)
    return lambda i: decor.frame(i / inputs.fps)


def _lit(inputs: SceneInputs, drawing: Image, calm: bool) -> Frame:
    """A picture lit from outside: a flame and its dust, or a cloud and a vignette by day (#310)."""
    picture = decor_canvas(drawing, 1.0)
    light = inputs.light or (0.0, 0.25)
    decor = _decor(inputs, picture, drawing.shape, 1.0, light=light, lit=True, calm=calm)
    return lambda i: decor.frame(i / inputs.fps)


def lit_object(inputs: SceneInputs) -> Frame:
    """One object, lit from one side."""
    return _lit(inputs, inputs.images["lit_object"], calm=False)


def lit_character(inputs: SceneInputs) -> Frame:
    """The characters in their place, lit from one side (#382): no effect that would deform them."""
    return _lit(inputs, inputs.images["lit_character"], calm=True)


RECIPES: dict[str, Callable[[SceneInputs], Frame]] = {
    "lit_character": lit_character,
    "lit_object": lit_object,
    "living_set": living_set,
    "living_scene": living_scene,
}


def renderer(inputs: SceneInputs) -> Frame:
    """The frame function of the scene's recipe (``frame(i)`` is a BGR image of ``CANVAS`` size).

    Raises:
        RenderRefused: when a recipe cannot play the drawings.
        KeyError: for an unknown recipe.
    """
    return RECIPES[inputs.recipe](inputs)
