"""The camera of the whole film: what each scene aims at, and the overview at the end. Also the dive into an object."""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .affine import apply, compose, transform
from .arrays import Matrix, Points
from .camera import WIDTH, Camera, Move, Pose
from .curves import smoothstep
from .elements import ANCHOR, Block, Box

#: Nothing useful above this line of the screen, and no block below that one.
_SCREEN_TOP, _SCREEN_BOTTOM = 132, 1180
#: The overview starts this long before the end, and never sooner than that into the last scene.
_OVERVIEW_LEAD, _LAST_SCENE_HELD = 1.35, 1.2
#: A dive starts this long before its cut and lasts that long.
DIVE_LEAD, DIVE_LENGTH = 0.50, 0.92

Position = npt.NDArray[np.float64]


def _turned(point: Position, degrees: float) -> Position:
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    return np.array([point[0] * cos - point[1] * sin, point[0] * sin + point[1] * cos])


def aim(box: Box, lowest_label: float, captions_top: float, max_zoom: float) -> tuple[Position, float]:
    """The centre (in the block) and zoom that hold ``box`` in the safe part of the screen."""
    tall = box[3] - box[1]
    below = max(1, lowest_label - box[1])
    zoom = min(max_zoom, 980 / (box[2] - box[0]), 1045 / tall, (captions_top - _SCREEN_TOP) / below)
    top = min(ANCHOR[1] - zoom * tall / 2, captions_top - zoom * (lowest_label - box[1]), _SCREEN_BOTTOM - zoom * tall)
    return np.array([(box[0] + box[2]) / 2, box[1] + (ANCHOR[1] - top) / zoom]), zoom


@dataclass(frozen=True)
class Route:
    """The blocks as the camera meets them."""

    blocks: Sequence[Block]
    positions: Sequence[Position]
    tilts: Sequence[float]
    cuts: Sequence[float]
    captions_top: Sequence[float]
    columns: int
    dives: Collection[int]


def _scene_shots(route: Route, i: int) -> tuple[list[Pose], list[Move]]:
    """The travel to scene ``i`` and what is held there: the picture first, then the whole block."""
    block, start, end = route.blocks[i], route.cuts[i], route.cuts[i + 1]
    position, tilt, side = route.positions[i], route.tilts[i], 1 if i % 2 else -1
    poses: list[Pose] = []
    moves: list[Move] = []
    if i:
        if i in route.dives:
            moves.append(Move(start - 0.001, start + 0.001))
        else:
            moves.append(Move(start - 0.30, start + 0.32, 0.34 if i % route.columns else 0.42))
    reveal = block.starts_at - 0.12
    if reveal - start > 0.75 and end - reveal > 0.9 and i > 0:
        picture = block.picture_box
        centre, zoom = aim(picture, picture[1], route.captions_top[i], 1.16)
        x, y = position + _turned(centre, tilt)
        poses.append(
            Pose(float(x), float(y), zoom, -tilt * 0.6, drift_zoom=0.018, drift_angle=0.25 * side, start=start)
        )
        moves.append(Move(reveal - 0.10, reveal + 0.40))
    centre, zoom = aim(block.box, block.labels_bottom, route.captions_top[i], 1.08)
    x, y = position + _turned(centre, tilt)
    poses.append(
        Pose(float(x), float(y), zoom * 0.985, -tilt * 0.35, drift_zoom=0.012, drift_angle=-0.2 * side, start=reveal)
    )
    return poses, moves


def camera(route: Route) -> tuple[Camera, float]:
    """The camera of the film and the instant the overview starts."""
    poses: list[Pose] = []
    moves: list[Move] = []
    for i in range(len(route.blocks)):
        held, travelled = _scene_shots(route, i)
        poses += held
        moves += travelled
    pairs = list(zip(route.positions, route.blocks, strict=True))
    low = np.min([position + np.array(block.box[:2]) for position, block in pairs], 0)
    high = np.max([position + np.array(block.box[2:]) for position, block in pairs], 0)
    zoom = float(min(1010 / (high[0] - low[0]), 1700 / (high[1] - low[1])))
    x, y = (low + high) / 2
    end = route.cuts[-1]
    overview = max(route.cuts[-2] + _LAST_SCENE_HELD, end - _OVERVIEW_LEAD)
    poses.append(Pose(float(x), float(y - (960 - ANCHOR[1]) / zoom), zoom, drift_zoom=0.02, start=end))
    moves.append(Move(overview, max(end - 0.25, overview + 0.05)))
    return Camera(poses, moves, ANCHOR), overview


def dive_progress(t: float, cut: float) -> float:
    """0 before the dive into the scene that starts at ``cut``, 1 after."""
    u = (t - (cut - DIVE_LEAD)) / DIVE_LENGTH
    if u <= 0 or u >= 1:
        return 0.0 if u <= 0 else 1.0
    return float(0.5 * (2 * u) ** 2.6 if u < 0.5 else 1 - 0.5 * (2 - 2 * u) ** 2.6)


@dataclass(frozen=True)
class Dive:
    """The two worlds of a dive at one instant: the one left, and the one that opens inside the object."""

    outside: Matrix
    inside: Matrix
    #: The camera of the arriving scene, for its background.
    arriving: Matrix
    #: The ringed opening, on screen.
    opening: Points
    centre: Position
    #: How much the departing world is enlarged.
    scale: float
    progress: float


def dive(route: Route, film_camera: Camera, i: int, progress: float, t: float) -> Dive:
    """The dive into scene ``i``: the object of the previous block fills the screen and opens on the next."""
    cut = route.cuts[i]
    leaving = film_camera.matrix(min(t, cut - 0.002))
    arriving = film_camera.matrix(max(t, cut + 0.002))
    box = route.blocks[i - 1].focus_box
    assert box is not None, "a dive needs an object in the block it leaves"
    x, y = route.positions[i - 1]
    block = compose(leaving, transform(float(x), float(y), 1, route.tilts[i - 1]))
    radius_x, radius_y = max(26, (box[2] - box[0]) / 2), max(26, (box[3] - box[1]) / 2)
    middle_x, middle_y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    angles = np.linspace(0, 2 * math.pi, 90, endpoint=False)
    ellipse = apply(block, [(middle_x + radius_x * math.cos(a), middle_y + radius_y * math.sin(a)) for a in angles])
    start = ellipse.mean(0)
    # How far to enlarge until the object fills the screen.
    largest = 1650 / max(8, min(np.ptp(ellipse[:, 0]), np.ptp(ellipse[:, 1])) / 2)
    scale = math.exp(progress * math.log(largest))
    to = start + (np.array([WIDTH / 2, ANCHOR[1]]) - start) * smoothstep(progress * 2.2)
    side = 1 if i % 2 else -1
    enlarge = compose(
        transform(float(to[0]), float(to[1]), scale, 14 * progress * side),
        np.array([[1, 0, -start[0]], [0, 1, -start[1]]], float),
    )
    shrink = compose(
        transform(float(to[0]), float(to[1]), scale / largest, 14 * progress * side - 14 * side),
        np.array([[1, 0, -WIDTH / 2], [0, 1, -ANCHOR[1]]], float),
    )
    return Dive(
        compose(enlarge, leaving),
        compose(shrink, arriving),
        arriving,
        np.clip(apply(enlarge, ellipse), -20000, 20000),
        to,
        scale,
        progress,
    )
