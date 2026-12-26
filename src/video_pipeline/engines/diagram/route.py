"""Where the blocks go, on which background, where the camera dives and how low a label may sit."""

from __future__ import annotations

import math
from collections.abc import Sequence

import cv2
import numpy as np
import numpy.typing as npt

from .arrays import Image
from .palette import THEMES

#: Steps of the grid of the world.
COLUMN_STEP, ROW_STEP = 1420, 1500
#: The world is never taller nor wider than a phone screen by choice of the number of columns.
_SCREEN_SHAPE = 9 / 16
#: Lightness counts half in the distance between the background and the drawings.
_LAB_WEIGHTS = np.array([0.5, 1.2, 1.2])
#: Lowest point of a label without captions (screen pixels), and the margin kept above the captions.
_NO_CAPTIONS, _CAPTION_MARGIN = 1172.0, 36
#: Fewest scenes between two dives.
_DIVE_GAP = 3


def column_count(scenes: int) -> int:
    """2 to 5 columns: the number that gives the shape closest to a vertical screen."""
    return min(
        range(2, 6),
        key=lambda c: abs((c * COLUMN_STEP) / (math.ceil(scenes / c) * ROW_STEP) - _SCREEN_SHAPE),
    )


def layout(scenes: int) -> tuple[list[npt.NDArray[np.float64]], list[float]]:
    """The centre and the tilt (degrees) of each block, along a path that snakes down.

    A fixed seed: the same number of scenes always gives the same world.
    """
    columns = column_count(scenes)
    random = np.random.default_rng(11)
    positions = []
    for i in range(scenes):
        row, column = divmod(i, columns)
        if row % 2:
            column = columns - 1 - column
        x = column * COLUMN_STEP + random.uniform(-40, 40)
        positions.append(np.array([x, row * ROW_STEP + random.uniform(-45, 45)]))
    tilts = [(1 if i % 2 else -1) * (0.5 + 0.7 * random.random()) for i in range(scenes)]
    return positions, tilts


def theme_for(drawings: Sequence[Image]) -> str:
    """The background whose colour is the farthest from the drawings: they always stand out."""
    means = [
        cv2.cvtColor(cv2.resize(drawing, (24, 40), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
        .reshape(-1, 3)
        .astype(np.float32)
        .mean(0)
        for drawing in drawings
    ]
    mean = np.mean(means, 0)
    distances = {}
    for name, theme in THEMES.items():
        colour = cv2.cvtColor(np.array([[theme.background]], np.uint8), cv2.COLOR_BGR2LAB)[0, 0]
        distances[name] = float(np.linalg.norm((colour.astype(np.float32) - mean) * _LAB_WEIGHTS))
    return max(distances, key=lambda name: distances[name])


def dives(objects: Sequence[str], links: Sequence[str]) -> dict[int, str]:
    """The scenes the camera dives into, with the object it goes through.

    Args:
        objects: by scene, the object it is about (empty when none).
        links: by scene, the word on the arrow that leaves it: a scene with one is followed by its arrow.
    """
    found: dict[int, str] = {}
    for i in range(1, len(objects)):
        same = objects[i] and objects[i] == objects[i - 1]
        if same and not links[i - 1] and all(i - j >= _DIVE_GAP for j in found):
            found[i] = objects[i]
    return found


def _seconds(stamp: str) -> float:
    return sum(float(part) * unit for part, unit in zip(stamp.split(":"), (3600, 60, 1), strict=True))


def caption_tops(captions: str, cuts: Sequence[float]) -> list[float]:
    """For each scene, the lowest point a label may reach on screen: just above its captions.

    Args:
        captions: the content of ``captions.ass``, empty when there is none.
        cuts: the bounds of the scenes, in seconds (one more than there are scenes).
    """
    height = 1920.0
    styles: dict[str, tuple[float, float]] = {}
    events: list[tuple[float, float, float]] = []
    for line in captions.splitlines():
        if line.startswith("PlayResY:"):
            height = float(line.partition(":")[2])
        elif line.startswith("Style:"):
            fields = line[6:].split(",")
            styles[fields[0].strip()] = (float(fields[2]), float(fields[21]))
        elif line.startswith("Dialogue:"):
            fields = line.split(",", 9)
            size, margin = styles.get(fields[3].strip(), (0.0, 0.0))
            if not size:
                continue
            top = height - margin - (fields[9].count("\\N") + 1) * size - 0.15 * size - 6
            events.append((_seconds(fields[1]), _seconds(fields[2]), top * 1920 / height))
    return [
        min(
            (top for start, end, top in events if end > cuts[i] + 0.05 and start < cuts[i + 1] - 0.05),
            default=_NO_CAPTIONS,
        )
        - _CAPTION_MARGIN
        for i in range(len(cuts) - 1)
    ]
