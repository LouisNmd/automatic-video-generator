"""The mark of a lit drawing: where its source of light is (#310, #382). A clicked mark is never recomputed.

Conventions: x over the width, y over the height of the drawing (0 to 1).
"""

from __future__ import annotations

from ....core.drawings import Mark, Marks

__all__ = ["light_marks", "merge"]


def light_marks(side: str) -> Marks:
    """The source starts on the side the drawing was asked to be lit from."""
    mark = Mark(x=1.0 if side == "right" else 0.0, y=0.25, confidence=0.8)
    return Marks(points={"light": mark}, confidence=0.8)


def merge(fresh: Marks, previous: Marks | None) -> Marks:
    """Keep every clicked mark of ``previous``: a mark the user clicked is never recomputed over."""
    if previous is None:
        return fresh
    for name, mark in previous.points.items():
        if mark.source == "click":
            fresh.points[name] = mark
    if fresh.points:
        fresh.confidence = round(min(m.confidence if m.source == "computed" else 1.0 for m in fresh.points.values()), 3)
    return fresh
