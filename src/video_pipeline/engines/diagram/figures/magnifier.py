"""« Loupe »: the object circled, and either its label on the picture (a big object) or a copy that leaves it."""

from __future__ import annotations

import math

import numpy as np

from ..affine import apply, compose, scale_of, transform
from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_in_out, lerp
from ..elements import BLOCK_HEIGHT, BLOCK_WIDTH, Box
from ..ink import arrow, bezier, portion, scribble, stroke
from ..lettering import label
from ..palette import INK, YELLOW
from ..sprite import Sprite, paste
from .common import Figure

#: The copy may reach a little out of the block.
_LIMITS = (-BLOCK_WIDTH / 2 - 30, -BLOCK_HEIGHT / 2 - 20, BLOCK_WIDTH / 2 + 30, BLOCK_HEIGHT / 2 + 30)


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    box = builder.focus_box
    if box is None:
        return
    if builder.inputs.moving:
        _apart(builder)
    elif box[2] - box[0] > 0.40 * builder.width:
        _circle(builder, box)
    else:
        _take_out(builder, box)


def _circle(builder: BlockBuilder, box: Box) -> None:
    """A big object: circled, its label beside."""
    width, height, first = builder.width, builder.height, builder.first
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    text = label(builder.sheet.text, 80, max_width=700)
    radius_x = min(width * 0.46, (box[2] - box[0]) / 2 + 18)
    radius_y = min(height * 0.46, (box[3] - box[1]) / 2 + 18)
    x = min(max(x, -width / 2 + radius_x - 10), width / 2 - radius_x + 10)
    y = min(max(y, -height / 2 + radius_y - 10), height / 2 - radius_y + 10)
    preferred: list[tuple[float, float]] = [(sx * 250, sy * 440) for sy in (1, -1) for sx in (1, -1)]
    obstacles = [(box, 1.2) if other is box else (other, weight) for other, weight in builder.obstacles]
    where = builder.place(text.width, text.height, preferred, obstacles)
    ring = scribble(x, y, radius_x, radius_y, 1.10, builder.index + 3, 0)
    builder.notes.append(f"« {builder.focus_name} » : entouré")

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        part = portion(ring, 0, ease_in_out((t - first + 0.20) / 0.5, 2.2))
        if part is not None:
            moved, scale = apply(matrix, part), scale_of(matrix)
            stroke(image, moved, INK, 24 * scale)
            stroke(image, moved, YELLOW, 13 * scale)

    builder.add(first - 0.2, (x - radius_x, y - radius_y, x + radius_x, y + radius_y), draw, layer=1)
    builder.pose(text, where.x, where.y, first + 0.16, -3 if where.x < 0 else 3, impact=True, layer=3)


def _apart(builder: BlockBuilder) -> None:
    """Over a clip: the magnified copy and its label alone, nothing that points at a place of the picture."""
    first = builder.first
    text = label(builder.sheet.text, 70, max_width=560)
    copy, half_wide, half_tall, _ = builder.copy_of(builder.focus_name, 420, round_only=True)
    wide, tall = max(2 * half_wide, text.width), 2 * half_tall + text.height - 26
    preferred: list[tuple[float, float]] = [(sx * 300, sy * 300) for sx in (1, -1) for sy in (1, -1)]
    where = builder.place(wide, tall, preferred, limits=_LIMITS)
    builder.notes.append(f"Clip : « {builder.focus_name} » montré à part, sans repère sur l'image")
    top = where.y - tall / 2 + half_tall
    builder.pose(copy, where.x, top, first, -3 if where.x > 0 else 3, layer=2)
    builder.pose(text, where.x, where.y + tall / 2 - text.height / 2, first + 0.30, -3 if where.x > 0 else 3, layer=3)


def _take_out(builder: BlockBuilder, box: Box) -> None:
    """A small object: circled, and a copy comes out of the picture with its label under it."""
    first = builder.first
    text = label(builder.sheet.text, 70, max_width=560)
    preferred: list[tuple[float, float]] = [(sx * 300, sy * 300) for sx in (1, -1) for sy in (1, -1)]
    preferred += [(300, 0), (-300, 0), (0, 330), (0, -330)]
    for size in (470, 420, 370, 320):
        copy, half_wide, half_tall, how = builder.copy_of(builder.focus_name, size)
        wide, tall = max(2 * half_wide, text.width), 2 * half_tall + text.height - 26
        where = builder.place(wide, tall, preferred, limits=_LIMITS)
        if where.cost < 0.35:
            break
    builder.notes.append(f"« {builder.focus_name} » : {how}")
    x, top = where.x, where.y - tall / 2 + half_tall
    text_y = where.y + tall / 2 - text.height / 2
    _add_copy(builder, box, copy, (x, top), (half_wide, half_tall))
    builder.pose(text, x, text_y, first + 0.30, -3 if x > 0 else 3, layer=3)


def _add_copy(
    builder: BlockBuilder, box: Box, copy: Sprite, at: tuple[float, float], half: tuple[float, float]
) -> None:
    """The ring on the object, the arrow to its copy and the copy that travels there in an arc."""
    first = builder.first
    (x, y), (half_wide, half_tall) = at, half
    from_x, from_y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    radius_x, radius_y = min(230, (box[2] - box[0]) / 2 + 22), min(300, (box[3] - box[1]) / 2 + 22)
    ring = scribble(from_x, from_y, radius_x, radius_y, 1.12, builder.index + 3, 0)
    smallest = max(0.12, (box[2] - box[0]) / (2 * half_wide))

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        part = portion(ring, 0, ease_in_out((t - first + 0.30) / 0.34, 2.2))
        scale = scale_of(matrix)
        if part is not None:
            moved = apply(matrix, part)
            stroke(image, moved, INK, 20 * scale)
            stroke(image, moved, YELLOW, 11 * scale)
        way = np.array([x - from_x, y - from_y], float)
        length = np.hypot(*way)
        unit = way / max(1, length)
        leave = min(length * 0.4, (abs(way[0]) * radius_x + abs(way[1]) * radius_y) / max(1, length) + 8)
        start = np.array([from_x, from_y]) + unit * leave
        end = np.array([x, y]) - unit * (half_wide * 0.93)
        if length > half_wide + 90:
            bend = np.array([-way[1], way[0]]) / length * 46
            path = bezier(start, start + (end - start) * 0.35 + bend, start + (end - start) * 0.7 + bend, end)
            arrow(image, path, matrix, 17, YELLOW, ease_in_out((t - first + 0.04) / 0.26, 2.2), outline_width=6)
        gone = ease_in_out((t - first) / 0.42, 2.4)  # the object leaves the picture and takes its place
        if gone > 0:
            arc = math.sin(math.pi * gone)
            placed = transform(
                lerp(from_x, x, gone),
                lerp(from_y, y, gone) - 90 * arc,
                lerp(min(1, smallest), 1, gone) * (1 + 0.05 * arc),
                (1 - gone) * -14 + (3 if x > 0 else -3),
            )
            paste(image, copy, compose(matrix, placed))

    builder.add(first - 0.3, (x - half_wide, y - half_tall, x + half_wide, y + half_tall), draw, layer=2)


FIGURE = Figure(build, "large")
