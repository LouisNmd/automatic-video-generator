"""One progress for a whole assembly (#525): a fraction from 0 to 1 that never goes back.

The total is counted in units: a frame to draw or to encode, weighted by what it costs next to the others. It is
known in two steps, because the keys of the diagram depend on the animations: first the animations to draw, which
take their share of the bar, then everything else, which fills what is left.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from loguru import logger

from ...core import events

#: The cost of one frame of each stage, and of the sound as a whole (in the same unit). First guesses: the journal
#: gives the duration and the frames of every stage, to set them from the Mac the videos are made on.
WEIGHTS = {
    "dessin 2D": 1.0,
    "clip": 0.2,
    "schéma": 1.0,
    "encodage": 0.2,
    "son": 60.0,
}
#: Sent again from this change on (or with a new sentence).
_STEP = 0.005
#: Not 100 % before the video is in place.
_ALMOST = 0.99


class AssemblyProgress:
    """Receives the advances of an assembly and says how far it is."""

    def __init__(self) -> None:
        self.value = 0.0
        self.label = ""
        self._sent = -1.0
        self._start, self._end, self._total, self._done = 0.0, 0.0, 0.0, 0.0

    def span(self, total: float, share: float = 1.0) -> None:
        """``total`` units are now to be done, over ``share`` of what is left of the bar."""
        self._start = self.value
        self._end = self.value + (1.0 - self.value) * share
        self._total, self._done = total, 0.0

    def advance(self, units: float) -> None:
        if self._total <= 0:
            return
        self._done = min(self._total, self._done + units)
        reached = self._start + (self._end - self._start) * self._done / self._total
        self.value = max(self.value, min(_ALMOST, reached))
        self._send()

    def say(self, label: str) -> None:
        self.label = label
        self._send(force=True)

    def finish(self) -> None:
        self.value = 1.0
        self._send(force=True)

    def _send(self, force: bool = False) -> None:
        if force or self.value - self._sent >= _STEP:
            self._sent = self.value
            events.progress("assemble", self.label, fraction=self.value)


@contextmanager
def timed(stage: str, frames: int) -> Iterator[None]:
    """Write in the journal how long a stage took for how many frames: what the weights are set from."""
    start = time.monotonic()
    yield
    logger.info(f"Assemblage, {stage} : {frames} images en {time.monotonic() - start:.1f} s")


#: A function told how many more frames are done.
OnFrames = Callable[[int], None]
