"""The colours of the edit, in BGR."""

from __future__ import annotations

from dataclasses import dataclass

from .arrays import Colour


def bgr(code: str) -> Colour:
    """``"#1b1720"`` → (blue, green, red)."""
    red, green, blue = (int(code[i : i + 2], 16) for i in (1, 3, 5))
    return blue, green, red


INK = bgr("#1b1720")
CREAM = bgr("#fff6e3")
YELLOW = bgr("#ffc62e")
RED = bgr("#e8412c")
ORANGE = bgr("#f58a1f")


@dataclass(frozen=True)
class Theme:
    """The background of the diagram and what is drawn on it."""

    background: Colour
    grid: Colour
    grid_strong: Colour
    arrow: Colour
    line: Colour
    border: Colour


THEMES: dict[str, Theme] = {
    "night": Theme(bgr("#1a1b46"), bgr("#292a5e"), bgr("#343675"), YELLOW, CREAM, CREAM),
    "paper": Theme(bgr("#ecd9b0"), bgr("#d9c391"), bgr("#d9c391"), RED, INK, CREAM),
    "brick": Theme(bgr("#5b2230"), bgr("#6d3040"), bgr("#7d3b4c"), YELLOW, CREAM, CREAM),
}
