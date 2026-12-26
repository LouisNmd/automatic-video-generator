"""The whole diagram: blocks along a path, the arrows between them and the camera that goes through.

One rule above all: **the frame at an instant is a pure function of that instant**. Nothing is carried from a frame
to the next, so a scene rendered alone gives the same pixels as in the whole video, and can be cached by itself.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

import cv2
import numpy as np

from ...core.diagram_plan import DiagramPlan, Sheet, Sightings
from ...core.timeline import SceneTiming
from .affine import apply, compose, transform
from .arrays import Image, Matrix
from .background import Backdrop, tile
from .block import BlockInputs, CastMember
from .camera import FPS, HEIGHT, WIDTH, motion_blur
from .curves import smoothstep
from .elements import ANCHOR
from .figures import build_block
from .ink import fill, stroke
from .links import draw_links, links
from .palette import INK, THEMES, YELLOW
from .route import column_count, dives, layout, theme_for
from .shots import Route, camera, dive, dive_progress


@dataclass(frozen=True)
class WorldInputs:
    """What the diagram is made of. No file is read by the engine itself."""

    #: A plan that can be drawn: one sheet per scene (``core.diagram_check.usable``).
    plan: DiagramPlan
    sightings: Sightings
    #: One 1080 × 1920 BGR drawing per scene.
    drawings: Sequence[Image]
    timings: Sequence[SceneTiming]
    #: By scene, the lowest point a label may reach on screen (``route.caption_tops``).
    captions_top: Sequence[float]
    cast: Mapping[str, CastMember] = field(default_factory=dict)
    #: The scenes that play a clip: nothing is drawn at a place of their picture, and no dive touches them.
    moving: frozenset[int] = frozenset()


def cuts_of(timings: Sequence[SceneTiming]) -> list[float]:
    """The bounds of the scenes: one more than there are scenes."""
    return [timing.start for timing in timings] + [timings[-1].start + timings[-1].duration]


def focused_objects(plan: DiagramPlan, sightings: Sightings, count: int) -> list[str]:
    """By scene, the object it is about: the one its sheet names, else the first one seen."""
    found = []
    for i in range(count):
        seen = sightings.scene(i).objects
        found.append(plan.sheet(i).focus or (seen[0].name if seen else ""))
    return found


class World:
    """Built once for a video (a few seconds), then asked for any frame."""

    def __init__(self, inputs: WorldInputs) -> None:
        self.inputs = inputs
        count = len(inputs.timings)
        self.cuts = cuts_of(inputs.timings)
        self.theme = theme_for(inputs.drawings)
        self.positions, self.tilts = layout(count)
        sheets = [inputs.plan.sheet(i) for i in range(count)]
        self.links_words = [sheet.link for sheet in sheets]
        focused = focused_objects(inputs.plan, inputs.sightings, count)
        # No dive from or to a clip: its object may not be where it was read.
        focused = ["" if {i, i - 1} & inputs.moving else name for i, name in enumerate(focused)]
        self.dives = dives(focused, self.links_words)
        self.blocks = [build_block(self._block_inputs(i, sheet)) for i, sheet in enumerate(sheets)]
        # A dive goes through an object: a block that shows none keeps its arrow.
        self.dives = {i: name for i, name in self.dives.items() if self.blocks[i - 1].focus_box is not None}
        self.route = Route(
            self.blocks, self.positions, self.tilts, self.cuts, inputs.captions_top, column_count(count), self.dives
        )
        self.camera, self.overview_at = camera(self.route)
        self.links = links(self.route, self.links_words, self.theme)
        self.backdrop = Backdrop(tile(THEMES[self.theme]))

    def belief_of(self, sheet: Sheet) -> Sheet | None:
        if sheet.figure != "verdict":
            return None
        sheets = (entry.sheet for entry in self.inputs.plan.scenes.values())
        return next((s for s in sheets if s.figure == "belief" and s.belief == sheet.belief), None)

    def _block_inputs(self, i: int, sheet: Sheet) -> BlockInputs:
        inputs = self.inputs
        return BlockInputs(
            index=i,
            sheet=sheet,
            sighting=inputs.sightings.scene(i),
            drawing=inputs.drawings[i],
            timing=inputs.timings[i],
            start=self.cuts[i],
            end=self.cuts[i + 1],
            captions_top=inputs.captions_top[i],
            theme=self.theme,
            belief=self.belief_of(sheet),
            cast=inputs.cast,
            dived_into=i in self.dives,
            moving=i in inputs.moving,
        )

    # ---------- what is on screen

    def _diving(self, t: float) -> tuple[int, float] | None:
        for i in self.dives:
            progress = dive_progress(t, self.cuts[i])
            if 0 < progress < 1:
                return i, progress
        return None

    def view(self, t: float) -> Matrix:
        """The camera as the motion blur sees it: in a dive, the zoom of the dive itself."""
        diving = self._diving(t)
        if diving is None:
            return self.camera.matrix(t)
        zoom = float(np.exp(diving[1] * 3.4 * 0.55))
        aim = transform(WIDTH / 2, ANCHOR[1], zoom)
        return compose(aim, np.array([[1, 0, -WIDTH / 2], [0, 1, -ANCHOR[1]]], float))

    def on_screen(self, t: float, matrix: Matrix, before: int | None = None, only: int | None = None) -> Iterator[int]:
        """The blocks to draw at ``t`` seen through ``matrix``.

        Args:
            before: only the blocks before this one (the world a dive leaves).
            only: that block alone (the world a dive opens).
        """
        for i, block in enumerate(self.blocks):
            start = self.cuts[i]
            if t < start - 0.55 or (t < start - 0.2 and i not in self.dives):
                break
            hidden = only is None and before is None and i in self.dives and t < start - 0.45
            if hidden or (before is not None and i >= before) or (only is not None and i != only):
                continue
            x0, y0, x1, y1 = block.box
            corners = apply(
                matrix, [self.positions[i] + (x, y) for x in (x0 - 150, x1 + 150) for y in (y0 - 150, y1 + 150)]
            )
            across, down = corners[:, 0], corners[:, 1]
            if across.max() > -80 and across.min() < WIDTH + 80 and down.max() > -80 and down.min() < HEIGHT + 80:
                yield i

    def block_matrix(self, matrix: Matrix, i: int) -> Matrix:
        x, y = self.positions[i]
        return compose(matrix, transform(float(x), float(y), 1, self.tilts[i]))

    def _scene(
        self,
        t: float,
        matrix: Matrix,
        before: int | None = None,
        only: int | None = None,
        background: Matrix | None = None,
    ) -> Image:
        image = self.backdrop.view(matrix if background is None else background)
        for i in self.on_screen(t, matrix, before, only):
            placed = self.block_matrix(matrix, i)
            for element in self.blocks[i].elements:
                if t >= element.at - 0.5:
                    element.draw(image, placed, t)
        if only is None:
            draw_links(image, matrix, t, self.links, self.theme, set(self.dives))
        return image

    def draw(self, t: float) -> Image:
        """The frame at ``t``, without motion blur."""
        diving = self._diving(t)
        if diving is None:
            return self._scene(t, self.camera.matrix(t))
        i, progress = diving
        found = dive(self.route, self.camera, i, progress, t)
        image = self._scene(t, found.outside, before=i)
        mask = np.zeros((HEIGHT, WIDTH), np.uint8)
        fill(mask, found.opening, (255,))
        opacity = smoothstep(progress * 7)
        if opacity < 1:
            mask = np.asarray(cv2.convertScaleAbs(mask, alpha=opacity), dtype=np.uint8)
        inside = self._scene(t, found.inside, only=i, background=found.arriving)
        window = cv2.merge([mask] * 3)
        kept = cv2.multiply(image, cv2.bitwise_not(window), scale=1 / 255.0)
        image = np.asarray(cv2.add(kept, cv2.multiply(inside, window, scale=1 / 255.0)), dtype=np.uint8)
        if np.abs(found.opening - found.centre).max() < 6000:
            stroke(image, found.opening, INK, min(70, 14 * found.scale**0.7), closed=True)
            stroke(image, found.opening, YELLOW, min(44, 8 * found.scale**0.7), closed=True)
        return image

    def frame(self, number: int, fps: int = FPS) -> Image:
        """Frame ``number`` of the video, motion blur included."""
        return motion_blur(self.draw, self.view, number / fps)

    def shown_during(self, frames: range, fps: int = FPS) -> list[int]:
        """The scenes whose drawing or diagram appears in ``frames``, found by geometry alone (nothing is drawn)."""
        seen: set[int] = set()
        for number in frames:
            # The motion blur reaches a little before and after the frame.
            for t in ((number - 0.3) / fps, (number + 0.3) / fps):
                diving = self._diving(t)
                if diving is None:
                    seen.update(self.on_screen(t, self.camera.matrix(t)))
                    continue
                i, progress = diving
                found = dive(self.route, self.camera, i, progress, t)
                seen.update(self.on_screen(t, found.outside, before=i))
                seen.update(self.on_screen(t, found.inside, only=i))
        return sorted(seen)
