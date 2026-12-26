"""The automatic control of a layout: labels that cover each other, and content out of its block.

``overlaps`` looks at the blocks alone; ``off_screen`` at what the camera of the film shows.
"""

from __future__ import annotations

from collections.abc import Sequence

from .affine import apply
from .camera import HEIGHT, WIDTH
from .elements import BLOCK_HEIGHT, BLOCK_WIDTH, Block, Box, Element
from .world import World

#: No label goes above this line of the screen.
_TOP = 60


def _covered(first: Box, second: Box) -> float:
    """The share of the smaller box that the other covers."""
    across = max(0, min(first[2], second[2]) - max(first[0], second[0]))
    down = max(0, min(first[3], second[3]) - max(first[1], second[1]))
    smaller = min((first[2] - first[0]) * (first[3] - first[1]), (second[2] - second[0]) * (second[3] - second[1]))
    return across * down / smaller if smaller > 0 else 0


def overlaps(blocks: Sequence[Block]) -> list[str]:
    """What to look at, in French; empty when the layout is clean."""
    found = []
    for number, block in enumerate(blocks, 1):
        front = [e for e in block.elements if e.layer >= 2]
        for i, one in enumerate(front):
            for other in front[i + 1 :]:
                share = _covered(one.box, other.box)
                if share > 0.5:
                    found.append(f"scène {number} : deux éléments se recouvrent ({share:.0%})")
        x0, y0, x1, y1 = block.box
        if x1 - x0 > BLOCK_WIDTH + 70 or y1 - y0 > BLOCK_HEIGHT + 120:
            found.append(f"scène {number} : le schéma déborde ({x1 - x0:.0f} × {y1 - y0:.0f})")
    return found


def _instants(world: World, i: int, element: Element) -> list[float]:
    """Three instants of scene ``i`` at which ``element`` is settled: just shown, half way, about to leave."""
    start, end = world.cuts[i], world.cuts[i + 1]
    instants = [max(element.at + 0.4, start + 0.45), (start + end) / 2, min(end, world.overview_at) - 0.36]
    return [t for t in instants if element.at + 0.3 <= t <= end - 0.3]


def off_screen(world: World) -> list[str]:
    """Labels hidden by the captions or out of frame, seen through the camera of the film (French)."""
    found = []
    for i, block in enumerate(world.blocks):
        captions = world.inputs.captions_top[i]
        for element in block.elements:
            if element.layer < 2:
                continue
            x0, y0, x1, y1 = element.box
            for t in _instants(world, i, element):
                corners = apply(
                    world.block_matrix(world.camera.matrix(t), i), [(x, y) for x in (x0, x1) for y in (y0, y1)]
                )
                across, down = corners[:, 0], corners[:, 1]
                hidden = down.max() > captions + 36
                outside = down.max() > HEIGHT or down.min() < _TOP or across.min() < 0 or across.max() > WIDTH
                if hidden or outside:
                    where = "sous les sous-titres" if hidden else "hors de l'écran"
                    found.append(f"scène {i + 1} : une étiquette est {where} à {t:.1f} s")
    return found
