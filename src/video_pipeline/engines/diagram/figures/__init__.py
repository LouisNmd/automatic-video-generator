"""One module per figure; this table is the only registry. Adding one: a value of ``core.diagram_plan.Figure``, a line
of ``FIGURES`` there, a module here and its line below."""

from __future__ import annotations

from ..block import BlockBuilder, BlockInputs
from ..elements import Block
from . import (
    belief,
    comparison,
    equation,
    label,
    magnifier,
    measure,
    number,
    parts,
    picture,
    question,
    relation,
    timeline,
    verdict,
)
from .common import Figure

FIGURES: dict[str, Figure] = {
    "label": label.FIGURE,
    "question": question.FIGURE,
    "magnifier": magnifier.FIGURE,
    "measure": measure.FIGURE,
    "belief": belief.FIGURE,
    "verdict": verdict.FIGURE,
    "relation": relation.FIGURE,
    "equation": equation.FIGURE,
    "timeline": timeline.FIGURE,
    "number": number.FIGURE,
    "comparison": comparison.FIGURE,
    "list": parts.FIGURE,
    "picture": picture.FIGURE,
}


def build_block(inputs: BlockInputs) -> Block:
    """The block of one scene."""
    figure = FIGURES[inputs.sheet.figure]
    builder = BlockBuilder(inputs, figure.layout)
    figure.build(builder)
    return builder.finish()
