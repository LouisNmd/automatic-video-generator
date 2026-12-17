"""The six plan types of the 2D engine (#180): crossing, crowd, entrance, close-up, living set, presence.

A recipe is a function of the time: ``renderer(inputs)`` returns a function ``frame(i) -> BGR image``. Nothing here
draws at random, calls an API or depends on the order of the frames, so two renders give the same pixels. The
formulas and constants are the ones of the prototype that Louis validated (« claude/moteur-animation-algorithme »).

* **Entrance**: the subject slides in and is *in place on the trigger word*, with no bounce and no squash.
* **Crowd**: three rows (far, the subject, near) cut in equal parts; weak agitation before the trigger word, an
  explosion on it, each person hopping with its own offset.
* **Close-up**: breathing, a slight head tilt, a blink about every 2 s with a half-closed frame in between.
* **Crossing**: a walker crosses a single decor, fixed camera, with a cycle of whole frames.
* **Living set** and **presence**: the decor alone, or one character that breathes and moves a little.

The first scene of a video (``SceneInputs.opening``) is played with the action under way from the first frame
(#191): the eyes open at once, the walker is already in the frame and walking, the
arrival starts in view, the crowd is already agitated, the character breathes and the cloth moves from the start.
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
from ..layers.models import Marks
from . import layer as lay
from .ambience import Snow, chimneys, dust_motes, glow, is_daytime, smoke
from .curves import clamp01, smooth
from .foliage import Foliage, foliage_mask, has_foliage
from .layer import Image
from .nature import Water, has_water, water_mask
from .sky import Birds, Clouds, cloud_mask, has_birds, has_clouds, sky_mask
from .table import CANVAS, FRAMINGS, ROW_WIDTH, cover, ground_line, subject_scale
from .underwater import Underwater, has_underwater
from .walker import Cycle, PaperWalker, make_walker

__all__ = ["Frame", "RenderRefused", "SceneInputs", "blink", "renderer"]

Frame = Callable[[int], Image]
TWO_PI = 2 * math.pi
#: The arrival lasts this long and ends on the trigger word.
ARRIVAL = 0.85
#: Blink: first one, then every ``BLINK_EVERY`` seconds; closed for 4/30 s, half-closed just before and after.
BLINK_FIRST, BLINK_EVERY = 1.15, 1.9
#: Crowd: share of the explosion reached at the trigger word, time the build-up lasts.
CROWD_CALM, CROWD_RISE = 0.10, 0.30
#: Where the rows of a crowd stand (bottom, share of the height), and how many people they hold.
ROW_BOTTOM = {"far": 0.69, "near": 1.10}
ROW_COUNT = {"far": 7, "near": 4}
#: First scene: share of the arrival already done on the first frame, agitation of the crowd
#: from the first frame, how long the closed eyes of the opening stay closed and how long they take to open (s),
#: where the walker stands on the first frame (share of the width) and how much stronger the breathing is.
OPEN_ARRIVAL = 0.30
OPEN_CROWD = 0.45
OPEN_EYES_CLOSED, OPEN_EYES_HALF = 3 / 30, 6 / 30
OPEN_WALKER_AT = 0.25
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
    #: ``decor``, ``walker``, ``profile``, ``standing``, ``face``, ``face_closed``, ``crowd_far``, ``crowd_near``.
    images: dict[str, Image]
    marks: dict[str, Marks | None] = field(default_factory=dict)
    #: The decor description of the script (English): words such as « snow » switch the weather on.
    decor_text: str = ""
    child: bool = False
    #: -1: walks or arrives from the right towards the left (the drawing's own direction); +1: mirrored.
    direction: int = -1
    #: Only for the crowd: the standing subject is hidden when absent.
    seed: int = 0
    #: The first scene of the video (#191): something of the subject already moves on the very first frame, so that
    #: the three first seconds do not start on a still picture. Only the first scene is concerned.
    opening: bool = False

    @property
    def tm(self) -> float:
        """The trigger instant (a third of the scene when the word was not found)."""
        return self.trigger if self.trigger is not None else self.frames / self.fps / 3


# ---------------------------------------------------------------------------------------------------- the decor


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

    The weather is chosen from the words of the decor description (``snow``, ``dust``) and from what the picture
    shows (chimneys), never at random; every particle has a fixed seed.
    """

    def __init__(self, image: Image, text: str, weather: bool, framing: str) -> None:
        self.base = _decor_canvas(image, framing)
        words = text.lower()
        self.glow = glow(self.base, 0.0 if is_daytime(words) else 1.0)
        self.snow: list[Snow] = []
        self.chimneys: list[tuple[float, float, float]] = []
        self.dust: Image | None = None
        self.water_area: Any = None
        # Under the water there is no surface, no sky, no tree and no bird: the whole picture ripples instead (#277).
        self.under = Underwater(self.base.shape[:2], self.base.shape[1] / 1080) if has_underwater(words) else None
        outdoors = self.under is None
        self.water = self._water(words) if outdoors else None
        self.foliage = self._foliage(words) if outdoors else None
        self.sky = sky_mask(self.base) if outdoors and (has_birds(words) or has_clouds(words)) else None
        self.birds = (
            Birds(self.sky, self.base.shape[:2], self.base.shape[1] / 1080)
            if self.sky is not None and has_birds(words)
            else None
        )
        self.clouds = self._clouds(words)
        if weather and "snow" in words:
            self.snow = [
                Snow(CANVAS, 70, 2.6, 70, -14, 11, 0.55, 2.0),
                Snow(CANVAS, 45, 4.2, 120, -22, 12, 0.8, 0.8),
                Snow(CANVAS, 18, 7.5, 210, -36, 13, 0.9, 3.0),
            ]
        if weather:
            self.chimneys = (
                chimneys(np.asarray(cv2.cvtColor(self.base, cv2.COLOR_BGR2BGRA), dtype=np.uint8))
                if "village" in words or "roof" in words or "chimney" in words
                else []
            )
        if weather and ("dust" in words or "sunbeam" in words or "light ray" in words):
            gray = cv2.cvtColor(self.base, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
            beam = np.asarray(cv2.GaussianBlur(np.clip((gray - 0.55) * 2.5, 0, 1), (0, 0), 25), dtype=np.float32)
            self.dust = np.asarray(beam * 255, dtype=np.uint8)

    @property
    def moves(self) -> bool:
        """Whether anything of this decor moves (lit windows, snow, smoke, dust, water, trees, sky or seabed)."""
        return bool(
            self.glow.box is not None
            or self.snow
            or self.chimneys
            or self.dust is not None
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
        mask = foliage_mask(self.base, self.water_area)
        return None if mask is None else Foliage(mask, self.base.shape[1] / 1080)

    def _water(self, words: str) -> Water | None:
        """The sea, lake or river of the picture, when the description names water and the picture shows it (#273)."""
        if not has_water(words):
            return None
        mask = water_mask(self.base)
        if mask is None:
            return None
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
        for s in self.snow:
            s.draw(out, t)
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
        return out


# ---------------------------------------------------------------------------------------------------- helpers


def _place(frame: Image, layer: Image, x: float, ground: float, scale: float, **kw: float) -> None:
    """Stand a premultiplied cut-out by its bottom middle on ``(x, ground)``."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    cut = lay.upscale(layer[top:bottom, left:right], scale, 0.15)
    h, w = cut.shape[:2]
    lay.put(frame, cut, lay.pose(x, ground, 1, kw.get("sy", 1.0), kw.get("rot", 0.0), w / 2, h, kw.get("shear", 0.0)))


def _shadow(frame: Image, x: float, ground: float, width: float) -> None:
    sh = lay.shadow(int(width), max(8, int(width * 0.13)), 0.35)
    lay.put(frame, sh, lay.pose(x, ground, 1, 1, 0, sh.shape[1] / 2, sh.shape[0] / 2))


def _subject(inputs: SceneInputs) -> tuple[Image, float, float]:
    """The subject's cut-out, its scale from the table and the ground line."""
    for role in ("walker", "profile", "standing"):
        if role in inputs.images:
            layer = matte_of(inputs.images[role])
            mask = alpha_mask(layer)
            return layer, subject_scale(mask, inputs.framing, inputs.child), ground_line(inputs.framing)
    raise RenderRefused("Pas de personnage à animer dans cette scène : refaites les calques (video-gen layers).")


# ---------------------------------------------------------------------------------------------------- recipes


def living_set(inputs: SceneInputs) -> Frame:
    """The decor alone: snow, smoke, flickering windows, dust and moving water, with nothing else."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, True, inputs.framing)
    if not decor.moves:
        # A decor with nothing to animate stays a still picture: say so instead of letting it pass unnoticed.
        logger.warning(
            "Décor sans mouvement : ni mer, ni neige, ni fumée, ni poussière, ni fenêtre allumée dans ce dessin."
        )
    return lambda i: decor.frame(i / inputs.fps)


def presence(inputs: SceneInputs) -> Frame:
    """One character standing: it breathes, moves its head a little and its clothes move in the wind."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, False, inputs.framing)
    layer, scale, ground = _subject(inputs)

    def frame(i: int) -> Image:
        t = i / inputs.fps
        out = decor.frame(t)
        gain = OPEN_BREATH if inputs.opening else 1.0
        breath = 1 + 0.008 * gain * math.sin(TWO_PI * 0.30 * t)
        _shadow(out, CANVAS.width / 2, ground, 0.3 * CANVAS.width)
        _place(
            out, layer, CANVAS.width / 2, ground, scale,
            sy=breath, rot=0.6 * gain * math.sin(TWO_PI * 0.17 * t), shear=0.012 * gain * math.sin(TWO_PI * 0.45 * t),
        )  # fmt: skip
        return out

    return frame


def entrance(inputs: SceneInputs) -> Frame:
    """The subject slides in from the edge and stands in place *on the trigger word*; nothing bounces."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, True, inputs.framing)
    layer, scale, ground = _subject(inputs)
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
            _shadow(out, x, ground, 0.3 * CANVAS.width)
            _place(out, layer, x, ground, scale)
        return out

    return frame


def crowd(inputs: SceneInputs) -> Frame:
    """Three rows: the far row, the subject, the near row; agitation before the word, explosion on it."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, False, inputs.framing)
    people: list[tuple[str, int, Image, float]] = []
    for rank, role in (("far", "crowd_far"), ("near", "crowd_near")):
        if role not in inputs.images:
            continue
        layer = matte_of(inputs.images[role])
        left, top, right, bottom = bbox(alpha_mask(layer))
        count = ROW_COUNT[rank]
        cut = layer[top:bottom, left:right]
        scale = min(1.4, ROW_WIDTH[rank] * CANVAS.width * count / max(1, cut.shape[1]))
        big = lay.upscale(cut, scale, 0.15)
        part = big.shape[1] // count
        for j in range(count):
            people.append((rank, j, np.ascontiguousarray(big[:, j * part : (j + 1) * part]), big.shape[1]))
    subject = None
    if "standing" in inputs.images:
        subject = _subject(inputs)
    tm = inputs.tm

    def energy(t: float) -> float:
        """Weak before the word, rising to the full explosion on it and staying there."""
        u = t - tm + 0.12
        calm = OPEN_CROWD if inputs.opening else CROWD_CALM  # first scene: a clear agitation from the start
        return calm + (1 - calm) * smooth(u / CROWD_RISE)

    def hop(rank: str, j: int, t: float, height: float) -> float:
        phase = (j * 0.37 + (0.5 if rank == "near" else 0.0)) % 1
        speed = 1.6 if rank == "far" else 2.1
        return energy(t) * height * 0.06 * abs(math.sin(math.pi * (speed * t + phase)))

    def frame(i: int) -> Image:
        t = i / inputs.fps
        out = decor.frame(t)
        for rank in ("far",):
            row = [p for p in people if p[0] == rank]
            for _, j, sprite, total in row:
                x0 = (CANVAS.width - total) / 2 + j * sprite.shape[1]
                y = ROW_BOTTOM[rank] * CANVAS.height - sprite.shape[0] - hop(rank, j, t, sprite.shape[0])
                lay.put(out, sprite, lay.pose(x0, y))
        if subject is not None:
            layer, scale, ground = subject
            _place(
                out,
                layer,
                CANVAS.width / 2,
                ground + 0.15 * CANVAS.height,
                scale,
                sy=1 + 0.02 * energy(t) * abs(math.sin(math.pi * 2.4 * t)),
            )
        for _, j, sprite, total in (p for p in people if p[0] == "near"):
            x0 = (CANVAS.width - total) / 2 + j * sprite.shape[1]
            y = ROW_BOTTOM["near"] * CANVAS.height - sprite.shape[0] - hop("near", j, t, sprite.shape[0])
            lay.put(out, sprite, lay.pose(x0, y))
        return out

    return frame


def blink(t: float, opening: bool = False) -> float:
    """State of the eyes at time ``t``: 0 open, 0.5 half-closed, 1 closed (a blink every 1.9 s from 1.15 s).

    ``opening``: the first scene starts with the eyes closed, which open at once (closed, half-closed, open).
    """
    if opening and t < OPEN_EYES_HALF:
        return 1.0 if t < OPEN_EYES_CLOSED else 0.5
    k = (t - BLINK_FIRST) / BLINK_EVERY
    if k < 0:
        return 0.0
    u = (k - math.floor(k)) * BLINK_EVERY
    if u < 1 / 30 or 5 / 30 <= u < 6.5 / 30:
        return 0.5
    return 1.0 if u < 5 / 30 else 0.0


def closeup(inputs: SceneInputs) -> Frame:
    """A face: it breathes, tilts a little and blinks about every two seconds (a half-closed frame in between)."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, False, inputs.framing)
    opened = matte_of(inputs.images["face"])
    closed = matte_of(inputs.images["face_closed"]) if "face_closed" in inputs.images else None
    left, top, right, bottom = bbox(alpha_mask(opened))
    scale = subject_scale(alpha_mask(opened), "close_up")
    marks = inputs.marks.get("face")
    h, w = opened.shape[:2]

    def pivot() -> tuple[float, float]:
        if marks is not None and "neck" in marks.points:
            return marks.points["neck"].x * w, marks.points["neck"].y * h
        return (left + right) / 2, float(bottom)

    px, py = pivot()
    x = (CANVAS.width - (right - left) * scale) / 2 - left * scale
    base_y = CANVAS.height - (bottom - top) * scale + 30 - top * scale
    ear = None
    if marks is not None and marks.flags.get("ears") and "ear_left" in marks.points:
        ear = [(marks.points[k].x * w, marks.points[k].y * h) for k in ("ear_left", "ear_right") if k in marks.points]
    big = lay.upscale(opened, scale, 0.15)
    big_closed = lay.upscale(closed, scale, 0.15) if closed is not None else None

    def frame(i: int) -> Image:
        t = i / inputs.fps
        out = decor.frame(t)
        state = blink(t, inputs.opening)
        img = big
        if big_closed is not None and state >= 1:
            img = big_closed
        elif big_closed is not None and state > 0:
            img = np.asarray(cv2.addWeighted(big, 0.5, big_closed, 0.5, 0), dtype=np.uint8)
        if ear is not None:
            img = _twitch(img, [(ex * scale, ey * scale) for ex, ey in ear], t, big.shape[1] * 0.04)
        breath = 1 + 0.006 * math.sin(TWO_PI * 0.25 * t)
        tilt = 0.0 if inputs.opening else 1.2 * math.sin(TWO_PI * 0.2 * t)  # first scene: the head does not turn
        lay.put(
            out, img,
            lay.pose(
                x + px * scale, base_y + py * scale, 1, breath, tilt,
                px * scale, py * scale,
            ),
        )  # fmt: skip
        return out

    return frame


def _twitch(img: Image, ears: list[tuple[float, float]], t: float, radius: float) -> Image:
    """An animal's ear moves, once in a while: a small disc around the ear tip turns a few degrees."""
    out = img.copy()
    for n, (ex, ey) in enumerate(ears):
        k = (t / 2.6 + 0.4 * n) % 1
        angle = 7.0 * math.sin(math.pi * k / 0.25) if k < 0.25 else 0.0
        if angle == 0.0:
            continue
        r = int(radius * 3)
        x0, y0 = max(0, int(ex) - r), max(0, int(ey) - r)
        patch = out[y0 : int(ey) + r, x0 : int(ex) + r]
        if patch.size == 0:
            continue
        m = cv2.getRotationMatrix2D((ex - x0, ey - y0 + r * 0.8), angle, 1.0)
        turned = cv2.warpAffine(patch, m, (patch.shape[1], patch.shape[0]), flags=cv2.INTER_LINEAR)
        yy, xx = np.mgrid[0 : patch.shape[0], 0 : patch.shape[1]]
        soft = np.clip(1 - np.hypot(xx - (ex - x0), yy - (ey - y0)) / r, 0, 1)[..., None].astype(np.float32)
        out[y0 : int(ey) + r, x0 : int(ex) + r] = (turned * soft + patch * (1 - soft)).astype(np.uint8)
    return np.asarray(out, dtype=np.uint8)


# ---------------------------------------------------------------------------------------------------- crossing


def crossing(inputs: SceneInputs) -> Frame:
    """A walker crosses a single decor, fixed camera; the step lasts a whole number of frames (16 to 24)."""
    decor = Decor(inputs.images["decor"], inputs.decor_text, False, inputs.framing)
    layer, scale, ground = _subject(inputs)
    if inputs.direction > 0:
        layer = lay.mirror(layer)
    knee = None
    walker = make_walker(layer, scale, knee)
    duration = inputs.frames / inputs.fps
    if isinstance(walker, PaperWalker):
        speed = 0.34 * CANVAS.width
        sg = inputs.direction
        # First scene: already in the frame on the first frame, and walking. The others cross from edge to edge.
        paper_start = (
            CANVAS.width * (0.5 - sg * OPEN_WALKER_AT)
            if inputs.opening
            else CANVAS.width / 2 - sg * speed * duration / 2
        )

        def paper(i: int) -> Image:
            t = i / inputs.fps
            out = decor.frame(t)
            x = paper_start + sg * speed * t
            _shadow(out, x, ground, 0.3 * CANVAS.width)
            walker.draw(out, x, ground, t)
            return out

        return paper
    step = walker.S
    n = int(np.clip(round(step * duration * inputs.fps / (CANVAS.width + 0.5 * walker.ht)), 16, 24))
    velocity = step / n
    sg = inputs.direction
    x0 = CANVAS.width / 2 - sg * velocity * inputs.frames / 2
    if inputs.opening:
        x0 = CANVAS.width * (0.5 - sg * OPEN_WALKER_AT)  # already in the frame on the first frame
    cycle = Cycle(walker, n, CANVAS)

    def frame(i: int) -> Image:
        out = decor.frame(i / inputs.fps)
        x = x0 + sg * velocity * i
        _shadow(out, x, ground, 0.3 * CANVAS.width)
        cycle.put(out, i, x, ground)
        return out

    return frame


RECIPES: dict[str, Callable[[SceneInputs], Frame]] = {
    "crossing": crossing,
    "crowd": crowd,
    "entrance": entrance,
    "closeup": closeup,
    "living_set": living_set,
    "presence": presence,
}


def renderer(inputs: SceneInputs) -> Frame:
    """The frame function of the scene's recipe (``frame(i)`` is a BGR image of ``CANVAS`` size).

    Raises:
        RenderRefused: when a recipe cannot play the drawings.
        KeyError: for an unknown recipe.
    """
    return RECIPES[inputs.recipe](inputs)
