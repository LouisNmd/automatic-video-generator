"""The picture of a block, still or alive: a 2D scene or a clip plays inside its frame (#514)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from .arrays import Image
from .frames import Frame, framed_again


@dataclass(frozen=True)
class Living:
    """The animation of one scene."""

    #: The first frame of the scene in the video, and how many it has.
    first: int
    count: int
    fps: int
    #: Frame ``k`` of the animation, 1080 × 1920 BGR; None when it cannot be had (the drawing is shown).
    read: Callable[[int], Image | None]

    def index(self, t: float) -> int:
        """Which frame of the animation is seen at ``t``: the first before the scene, the last after it."""
        return min(max(math.floor(t * self.fps + 1e-6) - self.first, 0), self.count - 1)


class Picture:
    """The framed drawing of a block, which takes the images of its animation when there is one."""

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.living: Living | None = None
        # The last two: a frame of the video blurred by the camera mixes two of the animation.
        self._made: dict[int, Frame] = {}

    def at(self, t: float) -> Frame:
        if self.living is None:
            return self.frame
        k = self.living.index(t)
        if k not in self._made:
            image = self.living.read(k)
            made = self.frame if image is None else framed_again(self.frame, image)
            self._made = {**dict(list(self._made.items())[-1:]), k: made}
        return self._made[k]
