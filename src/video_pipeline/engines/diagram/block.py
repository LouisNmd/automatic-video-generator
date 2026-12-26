"""One scene of the diagram: its framed drawing and the state its figure builds on. No file is read here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from ...core.diagram_check import spoken_at
from ...core.diagram_plan import SceneSighting, Sheet
from ...core.timeline import SceneTiming
from .affine import compose, transform
from .arrays import Image, Matrix
from .curves import clamp, overshoot, pop
from .cutout import Cutout, cut_out
from .elements import ANCHOR, Block, Box, Draw, Element
from .frames import framed, sticker
from .framing import Layout, frame_format, picture_window, pixels, project
from .ink import burst
from .lettering import label
from .living import Picture
from .palette import RED, THEMES
from .placing import BLOCK_LIMITS, Obstacle, Place, place
from .sprite import Sprite, paste


@dataclass(frozen=True)
class CastMember:
    """A character of the video, as a side of a relation shows it."""

    drawing: Image
    #: The head, in thousandths of that drawing.
    head: tuple[int, int, int, int]
    #: The name written under the medallion.
    name: str


@dataclass(frozen=True)
class BlockInputs:
    index: int
    sheet: Sheet
    sighting: SceneSighting
    #: 1080 × 1920, BGR.
    drawing: Image
    #: Word timings of the scene, in seconds of the video.
    timing: SceneTiming
    start: float
    end: float
    #: Top of the captions on screen during the scene: no label goes below.
    captions_top: float
    theme: str
    #: The sheet of the belief a verdict settles.
    belief: Sheet | None = None
    cast: Mapping[str, CastMember] = field(default_factory=dict)
    #: The camera dives from the previous scene into this one: the picture is already there.
    dived_into: bool = False
    #: The picture plays a clip: anything may move, so nothing is drawn at a precise place of it.
    moving: bool = False


class BlockBuilder:
    """What the figures share: the frame of the picture, the obstacles, the timing and the elements added."""

    def __init__(self, inputs: BlockInputs, layout: Layout) -> None:
        self.inputs, self.sheet, self.index = inputs, inputs.sheet, inputs.index
        self.theme = THEMES[inputs.theme]
        self.paper = inputs.theme == "paper"
        #: Odd scenes show their schema above the picture, the others below.
        self.flipped = inputs.index % 2 == 1 and inputs.index > 0
        self.lowest = inputs.captions_top - ANCHOR[1]
        self.elements: list[Element] = []
        self.obstacles: list[Obstacle] = []
        self.notes: list[str] = []
        self._cuts: dict[str, Cutout | None] = {}
        self._frame_picture(layout)
        self._note_what_is_seen()
        lift = (self.height - 540) / 4
        #: Middle of the schema zone.
        self.zone = -275 - lift if self.flipped else 275 + lift
        #: When the first trigger word is said.
        self.first = self.trigger()

    # ---------- the picture

    def _objects(self) -> dict[str, tuple[int, int, int, int]]:
        return {thing.name: thing.box for thing in self.inputs.sighting.objects}

    def sees(self, name: str) -> bool:
        return name in self._objects()

    def box_of(self, name: str) -> Box:
        """An object, in pixels of the drawing."""
        return pixels(self._objects()[name])

    def _frame_picture(self, layout: Layout) -> None:
        sheet, objects = self.sheet, self._objects()
        heads = [pixels(head) for head in self.inputs.sighting.heads]
        asked = sheet.focus or (sheet.left.name if sheet.left.kind == "object" else "")
        asked = asked if asked in objects else ""
        #: The object shown: the one the sheet names, else the first one seen.
        self.focus_name = asked or next(iter(objects), "")
        focus = self.box_of(self.focus_name) if self.focus_name else None
        self.width, self.height = frame_format(layout, heads, focus, bool(asked))
        #: Centre of the frame in the block.
        self.x, self.y = 0.0, 0.0
        if layout == "beside":
            shift = (self.height - 540) / 2
            self.y = 250 - shift + 10 if self.flipped else -255 + shift - 10
        elif layout == "narrow":
            self.x = -275.0 if self.index % 2 else 275.0
        weight = 1.5 if asked or not heads else 0.5
        self.window = picture_window(self.width, self.height, heads, focus, weight)
        self.picture = Picture(framed(self.inputs.drawing, self.window, self.width, self.height))
        self.heads = [self.in_block(head) for head in heads[:3]]
        self.focus_box = self.in_block(focus) if focus is not None else None
        self._add_picture()

    def in_block(self, box: Box) -> Box:
        """A box of the drawing, seen through the frame, in the block."""
        x0, y0, x1, y1 = project(self.window, self.width, self.height, box)
        return x0 + self.x, y0 + self.y, x1 + self.x, y1 + self.y

    def _note_what_is_seen(self) -> None:
        self.obstacles += [(box, 3.0) for box in self.heads]
        if self.focus_box is not None:
            self.obstacles.append((self.focus_box, 2.0))
        self.obstacles += [(self.in_block(self.box_of(n)), 1.0) for n in self._objects() if n != self.focus_name]

    def _add_picture(self) -> None:
        inputs, index = self.inputs, self.index
        start, end, x, y = inputs.start, inputs.end, self.x, self.y
        width, height, picture, line = self.width, self.height, self.picture, self.theme.line
        # The frame lands just before its scene; the first one is there from the first image and finishes landing.
        lands = 0 if index == 0 else start - 9 if inputs.dived_into else start - 0.14

        def draw(image: Image, matrix: Matrix, t: float) -> None:
            scale = overshoot(clamp((t + 0.16) / 0.36), 1.3) if index == 0 else pop(t - lands, 0.34, 1.35)
            if scale > 0:
                zoomed = scale * (1 + 0.006 * max(0, min(t, end) - start))
                turned = (1 - min(1, scale)) * (9 if index % 2 else -9)
                paste(image, picture.at(t), compose(matrix, transform(x, y, zoomed, turned)))
            if not inputs.dived_into:
                burst(
                    image, compose(matrix, transform(x, y)), width / 2 + 20, height / 2 + 20,
                    (t - lands - 0.10) / 0.32, line, 18, 9, index, 110,
                )  # fmt: skip

        self.add(-1, self.picture_box(), draw, layer=-1)

    def picture_box(self) -> Box:
        half_wide, half_tall = self.width / 2 + 20, self.height / 2 + 20
        return self.x - half_wide, self.y - half_tall, self.x + half_wide, self.y + half_tall

    # ---------- elements

    def add(self, at: float, box: Box, draw: Draw, layer: int = 0, is_label: bool = False) -> None:
        self.elements.append(Element(at, box, layer, draw, is_label))

    def pose(
        self,
        sprite: Sprite,
        x: float,
        y: float,
        at: float,
        degrees: float = 0,
        duration: float = 0.32,
        strength: float = 1.9,
        impact: bool = False,
        layer: int = 0,
    ) -> Box:
        """A sprite that pops at ``(x, y)`` at the instant ``at``, with impact strokes when asked."""
        wide, tall = getattr(sprite, "visible", (sprite.width, sprite.height))
        box = (x - wide / 2, y - tall / 2, x + wide / 2, y + tall / 2)
        line, seed = self.theme.line, self.index

        def draw(image: Image, matrix: Matrix, t: float) -> None:
            scale = pop(t - at, duration, strength)
            if scale > 0:
                turned = degrees + (1 - min(1, scale)) * -10
                paste(image, sprite, compose(matrix, transform(x, y, scale, turned)))
            if impact:
                burst(
                    image, compose(matrix, transform(x, y, 1, degrees)), sprite.width / 2 - 10,
                    sprite.height / 2 - 10, (t - at - 0.09) / 0.3, line, 14, 8, seed, 70,
                )  # fmt: skip

        self.add(at, box, draw, layer, is_label=True)
        return box

    def place(
        self,
        width: float,
        height: float,
        preferred: list[tuple[float, float]],
        obstacles: list[Obstacle] | None = None,
        limits: Box = BLOCK_LIMITS,
    ) -> Place:
        return place(width, height, preferred, self.obstacles if obstacles is None else obstacles, self.lowest, limits)

    # ---------- timing

    def trigger(self, k: int = 0) -> float:
        """When the element of the ``k``-th trigger word appears: just before it, inside the scene."""
        start, end = self.inputs.start, self.inputs.end
        heard = [spoken_at(self.inputs.timing, word) for word in self.sheet.triggers]
        said = [t for t in heard if t is not None]
        if k < len(said):
            moment = said[k]
        elif said:
            moment = said[-1] + 0.35 * (k - len(said) + 1)
        else:
            moment = start + 0.3 * (end - start)
        return min(max(moment - 0.06, start + 0.34), end - 0.55)

    def stamp_date(self) -> None:
        """The year said in the scene, stamped in red in a corner of the picture."""
        if not self.sheet.date:
            return
        stamp = label(self.sheet.date, 116, RED)
        left, right = self.x - self.width / 2 + 130, self.x + self.width / 2 - 130
        top, bottom = self.y - self.height / 2 + 10, self.y + self.height / 2 - 10
        where = self.place(stamp.width, stamp.height, [(left, top), (right, top), (left, bottom), (right, bottom)])
        said = spoken_at(self.inputs.timing, self.sheet.date)
        at = max(self.inputs.start + 0.30, (said or self.inputs.start) - 0.05)
        box = self.pose(stamp, where.x, where.y, at, -7 if where.x < 0 else 7, impact=True, layer=3)
        self.obstacles.append((box, 6.0))

    # ---------- objects

    def cutout(self, name: str) -> Cutout | None:
        if name not in self._cuts:
            self._cuts[name] = cut_out(self.inputs.drawing, self._objects()[name])
        return self._cuts[name]

    def copy_of(self, name: str, size: int, round_only: bool = False) -> tuple[Sprite, float, float, str]:
        """An object to show apart: cut out when it is safe, else in a round magnifier.

        Returns:
            The sprite, its half width and half height, and how it was made (French, for the notes).
        """
        cut = self.cutout(name)
        if cut is not None and not round_only:
            sprite: Sprite = sticker(self.inputs.drawing, cut.mask, cut.origin, size)
            return sprite, sprite.width / 2 - 14, sprite.height / 2 - 14, "objet découpé"
        x0, y0, x1, y1 = self.box_of(name)
        radius = min(max(max(x1 - x0, y1 - y0) * 0.62, 150), 520)
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        if (y1 - y0) > 1.5 * (x1 - x0) and (y1 - y0) > 420:
            radius = max(150, 0.72 * (x1 - x0))
            y = y0 + 0.86 * radius  # a very tall object: show its top
        x = min(max(x, radius), 1080 - radius) if radius < 540 else 540
        y = min(max(y, radius), 1920 - radius)
        side = int(size * 0.94)
        window = (x - radius, y - radius, x + radius, y + radius)
        sprite = framed(self.inputs.drawing, window, side, side, border=16, radius=0, circle=True)
        return sprite, side / 2 + 16, side / 2 + 16, "loupe"

    def finish(self) -> Block:
        elements = sorted(self.elements, key=lambda e: e.layer)
        boxes = [e.box for e in elements]
        box = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
        starts = min((e.at for e in elements if e.at > 0), default=self.inputs.start + 0.8)
        bottom = max((e.box[3] for e in elements if e.layer >= 2 or e.is_label), default=box[1])
        return Block(elements, box, self.picture_box(), self.focus_box, starts, bottom, self.picture, self.notes)
