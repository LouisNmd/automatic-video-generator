"""« Image seule »: the drawing alone, also the fallback of every refused sheet."""

from __future__ import annotations

from ..block import BlockBuilder
from .common import Figure


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()


FIGURE = Figure(build, "large")
