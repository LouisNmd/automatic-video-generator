"""The layout of the thirteen figures (#512): the same numbers as the reference prototype on its three stories."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import cv2
import numpy as np
import pytest

from tests.fixtures.diagram_drawings import Story
from video_pipeline.core.diagram_plan import FIGURES as SPECS
from video_pipeline.core.diagram_plan import LARGE, Bar, Node, Pair, Point, SceneSighting, Sheet, Thing
from video_pipeline.core.timeline import SceneTiming, WordTiming
from video_pipeline.engines.diagram.affine import transform
from video_pipeline.engines.diagram.block import BlockInputs
from video_pipeline.engines.diagram.checks import overlaps
from video_pipeline.engines.diagram.cutout import cut_out
from video_pipeline.engines.diagram.elements import BLOCK_HEIGHT, BLOCK_WIDTH, Block
from video_pipeline.engines.diagram.figures import FIGURES, build_block
from video_pipeline.engines.diagram.placing import place

STORIES = ("newton", "darwin", "tartaglia")


def test_every_figure_of_the_plan_has_a_module_and_the_large_ones_match() -> None:
    assert set(FIGURES) == set(SPECS)
    assert {name for name, figure in FIGURES.items() if figure.layout == "large"} == LARGE


def _close(mine: Any, expected: Any, tolerance: float) -> bool:
    return len(mine) == len(expected) and bool(np.all(np.abs(np.subtract(mine, expected)) <= tolerance))


#: The reference was measured with OpenCV 5.0. Another version draws text a few pixels wider or narrower (11 px at
#: most on the three stories with 5.1), which moves labels, never the frames nor the instants.
_TEXT = 1 if cv2.__version__.startswith("5.0") else 16


@pytest.mark.slow
@pytest.mark.parametrize("name", STORIES)
def test_the_layout_is_the_one_of_the_reference(name: str) -> None:
    story = Story(name)
    blocks: list[Block] = []
    for i, expected in enumerate(story.expected["scenes"]):
        block = build_block(story.inputs(i))
        blocks.append(block)
        where = f"{name} scène {i + 1} ({expected['figure']})"
        assert _close(block.box, expected["boite"], _TEXT), where
        assert _close([block.starts_at], [expected["apparition"]], 0.01), where
        assert len(block.elements) == len(expected["elements"]), where
        for element, wanted in zip(block.elements, expected["elements"], strict=True):
            assert element.layer == wanted["z"], where
            assert _close([element.at], [wanted["t"]], 0.01), where
            assert _close(element.box, wanted["boite"], 1 if element.layer < 0 else _TEXT), where
        image = np.zeros((1920, 1080, 3), np.uint8)
        for element in block.elements:
            element.draw(image, transform(540, 655), block.starts_at + 1.0)
        assert image.any()
    assert overlaps(blocks) == []


def _sheet(figure: str, word: str) -> Sheet:
    """A sheet of ``figure`` that uses every field, with ``word`` wherever a text is shown."""
    full = Sheet(
        figure=figure,  # type: ignore[arg-type]
        triggers=["voici", "puis"],
        text=word,
        title=word,
        focus="boîte",
        belief="idee",
        verdict="FAUX",
        kind="refuses",
        left=Node(kind="object", name="boîte"),
        right=Node(kind="text", name=word),
        pairs=[Pair(left=word, sign="≠", right=word), Pair(left=word, sign="=", right=word)],
        points=[Point(mark="1860", caption=word), Point(mark="+6", caption=word)],
        value=1234,
        before=word,
        unit=word,
        bars=[Bar(name=word, height=1, shown="1"), Bar(name="B", height=3, shown="× 3"), Bar(name="C", height=2)],
        direction="split",
        source=word,
        items=[word, "ROUGE", "B", "C", "D", "E"],
        date="1666",
    )
    return full


def _inputs(sheet: Sheet, sighting: SceneSighting, index: int = 1) -> BlockInputs:
    drawing = np.full((1920, 1080, 3), 90, np.uint8)
    words = [WordTiming(text=t, start=a, end=a + 0.3) for t, a in (("Voici", 4.5), ("1666", 5.0), ("puis", 6.0))]
    timing = SceneTiming(index=index, text="", audio_path="", start=4.0, duration=4.0, words=words)
    return BlockInputs(
        index=index,
        sheet=sheet,
        sighting=sighting,
        drawing=drawing,
        timing=timing,
        start=4.0,
        end=8.0,
        captions_top=1136,
        theme="night",
        belief=sheet.model_copy(update={"figure": "belief"}),
    )


SEEN = SceneSighting(objects=[Thing(name="boîte", box=(380, 500, 600, 640))], heads=[(300, 120, 700, 420)])
LONGEST = "UNE PHRASE DE CINQ MOTSXX"


def _draws(block: Block) -> None:
    image = np.zeros((1920, 1080, 3), np.uint8)
    for t in (4.0, 4.7, 5.2, 6.1, 7.9):
        for element in block.elements:
            element.draw(image, transform(540, 655), t)


@pytest.mark.slow
@pytest.mark.parametrize("figure", sorted(SPECS))
@pytest.mark.parametrize("word", ["ICI", LONGEST])
def test_each_figure_stays_in_its_block_even_with_the_longest_text(figure: str, word: str) -> None:
    for index in (1, 2):
        block = build_block(_inputs(_sheet(figure, word), SEEN, index))
        x0, y0, x1, y1 = block.box
        assert x1 - x0 <= BLOCK_WIDTH + 70 and y1 - y0 <= BLOCK_HEIGHT + 120, (figure, block.box)
        _draws(block)


@pytest.mark.parametrize(
    "sighting",
    [SceneSighting(), SceneSighting(heads=[(900, 960, 1000, 1000)])],
    ids=["nothing seen", "head out of frame"],
)
@pytest.mark.parametrize("figure", sorted(SPECS))
def test_a_scene_with_nothing_to_show_or_no_sheet_still_makes_a_block(figure: str, sighting: SceneSighting) -> None:
    bare = Sheet(figure=figure)  # type: ignore[arg-type]
    block = build_block(replace(_inputs(bare if figure == "picture" else _sheet(figure, "ICI"), sighting), belief=None))
    _draws(block)
    assert block.elements[0].layer == -1
    plain = build_block(_inputs(Sheet(), sighting))
    assert len(plain.elements) == 1


def test_a_label_avoids_a_face_and_never_goes_under_the_captions() -> None:
    face = ((-200.0, -100.0, 200.0, 200.0), 3.0)
    spot = place(300, 100, [(0, 0), (0, 400)], [face], lowest=480)
    assert spot.y == 400 and spot.cost < 0.1
    everywhere = ((-500.0, -530.0, 500.0, 530.0), 3.0)
    assert place(300, 100, [(0, 500)], [everywhere], lowest=200).y <= 150


def _plain() -> Any:
    return np.full((1920, 1080, 3), (60, 90, 140), np.uint8)


def test_only_a_clean_inked_shape_is_cut_out() -> None:
    image = _plain()
    diamond = np.array([(540, 780), (720, 960), (540, 1140), (360, 960)])
    cv2.fillPoly(image, [diamond], (40, 200, 240), cv2.LINE_AA)
    cv2.polylines(image, [diamond], True, (20, 20, 20), 10, cv2.LINE_AA)
    box = (333.0, 406.0, 667.0, 594.0)
    first, second = cut_out(image, box), cut_out(image, box)
    assert first is not None and second is not None and np.array_equal(first.mask, second.mask)
    assert cut_out(_plain(), box) is None
    assert cut_out(image, (500, 500, 505, 505)) is None
    assert cut_out(image, (333, 406, 450, 594)) is None
