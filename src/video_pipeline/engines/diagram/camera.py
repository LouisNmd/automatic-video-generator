"""The camera: held shots that drift slowly, fast travels between them, and their motion blur."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

import cv2
import numpy as np
import numpy.typing as npt

from .affine import apply, compose, invert, transform
from .arrays import Image, Matrix
from .curves import clamp, ease_in_out

WIDTH, HEIGHT, FPS = 1080, 1920, 30
#: Screen point the camera aims at.
ANCHOR = (540.0, 800.0)


@dataclass(frozen=True)
class Pose:
    """A held shot: what is aimed at at ``start``, and how it drifts per second."""

    x: float
    y: float
    zoom: float
    angle: float = 0.0
    drift_x: float = 0.0
    drift_y: float = 0.0
    #: Drift of the logarithm of the zoom.
    drift_zoom: float = 0.0
    drift_angle: float = 0.0
    start: float = 0.0


@dataclass(frozen=True)
class Move:
    """A travel from one pose to the next, stepping back by ``arc`` (log zoom) half way."""

    start: float
    end: float
    arc: float = 0.0


class Camera:
    """``poses[k + 1]`` is reached by ``moves[k]``."""

    def __init__(self, poses: Sequence[Pose], moves: Sequence[Move], anchor: tuple[float, float] = ANCHOR) -> None:
        self.poses, self.moves, self.anchor = list(poses), list(moves), anchor

    def _held(self, k: int, t: float) -> npt.NDArray[np.float64]:
        pose = self.poses[k]
        since = t - pose.start
        return np.array(
            [
                pose.x + pose.drift_x * since,
                pose.y + pose.drift_y * since,
                math.log(pose.zoom) + pose.drift_zoom * since,
                pose.angle + pose.drift_angle * since,
            ]
        )

    def _rest(self, k: int) -> npt.NDArray[np.float64]:
        pose = self.poses[k]
        return np.array([pose.x, pose.y, math.log(pose.zoom), pose.angle])

    def pose(self, t: float) -> npt.NDArray[np.float64]:
        """x, y, logarithm of the zoom and angle at ``t``: the zoom is interpolated as a logarithm."""
        now = self._held(0, t)
        for k, move in enumerate(self.moves):
            if t <= move.start:
                break
            progress = (t - move.start) / (move.end - move.start)
            eased = ease_in_out(progress, 3.2)
            target = self._held(k + 1, t)
            result = now + (target - now) * eased
            if progress < 1:
                result[2] -= move.arc * math.sin(math.pi * clamp(progress)) ** 2
            else:
                # A small damped bounce on arrival, not on the zoom.
                after = t - move.end
                bounce = (target - self._rest(k)) * 0.012 * math.exp(-8 * after)
                result += bounce * math.sin(2 * math.pi * 2.1 * after) * [1, 1, 0, 1]
            now = result
        return now

    def matrix(self, t: float, parallax: float = 1.0) -> Matrix:
        """World → screen at ``t``; ``parallax`` under 1 for what is farther than the diagram."""
        x, y, log_zoom, angle = self.pose(t)
        zoom = math.exp(log_zoom)
        if parallax != 1:
            zoom = 1 + (zoom - 1) * parallax
        aim = transform(*self.anchor, zoom, angle)
        return compose(aim, np.array([[1, 0, -x * parallax], [0, 1, -y * parallax]], float))


def screen_speed(matrix_at: Callable[[float], Matrix], t: float) -> float:
    """How many pixels the view moves between the two halves of a frame."""
    before, after = matrix_at(t - 0.25 / FPS), matrix_at(t + 0.25 / FPS)
    world = apply(invert(matrix_at(t)), [[200, 300], [880, 1500]])
    return float(np.abs(apply(before, world) - apply(after, world)).max())


def motion_blur(
    draw: Callable[[float], Image],
    matrix_at: Callable[[float], Matrix] | None,
    t: float,
    max_samples: int = 26,
) -> Image:
    """The frame at ``t``: one image when the view is still, else several averaged over 55 % of the frame."""
    speed = screen_speed(matrix_at, t) if matrix_at else 0
    samples = 1 if speed < 4 else min(max_samples, max(4, math.ceil(speed / 5)))
    if samples == 1:
        return draw(t)
    total = np.zeros((HEIGHT, WIDTH, 3), np.float32)
    for k in range(samples):
        cv2.accumulate(draw(t + ((k + 0.5) / samples - 0.5) * 0.55 / FPS), total)
    return np.asarray(cv2.convertScaleAbs(total, alpha=1 / samples), dtype=np.uint8)


@contextmanager
def single_thread() -> Iterator[None]:
    """OpenCV on one thread while rendering; the setting is global, so it is put back after."""
    before = cv2.getNumThreads()
    cv2.setNumThreads(1)
    try:
        yield
    finally:
        cv2.setNumThreads(before)
