"""The automatic control of a layout: labels that cover each other, and content out of its block.

The part about the screen (labels under the captions or out of frame) comes with the camera (#513).
"""

from __future__ import annotations

from collections.abc import Sequence

from .elements import BLOCK_HEIGHT, BLOCK_WIDTH, Block, Box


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
