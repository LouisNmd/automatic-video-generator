"""« Objet éclairé » (#310): new scripts draw their object scenes, older ones keep their still images."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from video_pipeline.layers.marks import light_marks
from video_pipeline.motion2d.recipes import SceneInputs, renderer
from video_pipeline.scene2d_choices import SceneChoice, resolved_mode

from .test_layers import make, make_script
from .test_staging import stage


def _object_script(lit: bool) -> dict:
    script = make_script()
    staging = script["scenes"][1]["staging"]
    staging.update(subject="object", object="a folded paper ballot")
    if lit:
        staging["lit_default"] = True
    return script


def _picture() -> np.ndarray:
    picture = np.full((960, 540, 3), 30, np.uint8)
    picture[300:700, 40:200] = (120, 170, 235)
    return picture


def test_only_a_new_script_draws_its_object_scenes_by_default() -> None:
    new = {"staging": stage("object", object="a pen").model_dump() | {"lit_default": True}}
    assert resolved_mode(new) == "2d"
    assert resolved_mode(new, SceneChoice(mode="still")) == "still"
    assert resolved_mode({"staging": stage("object", object="a pen").model_dump()}) == "still"


@pytest.mark.parametrize(("lit", "kinds"), [(True, ["lit_object"]), (False, [])])
def test_the_object_drawing_is_asked_only_for_a_new_script(tmp_path: Path, lit: bool, kinds: list[str]) -> None:
    generator, _ai = make()
    specs, _, unplayable = generator.specs(_object_script(lit), {1}, tmp_path)
    assert [s.kind for s in specs] == kinds and not unplayable
    if specs:
        assert "folded paper ballot" in specs[0].prompt and "No character" in specs[0].prompt


def test_the_light_is_found_on_its_side_and_asks_for_a_click_when_unsure() -> None:
    found = light_marks(_picture()).points["light"]
    assert found.x < 0.2 and found.trusted
    assert not light_marks(np.full((960, 540, 3), 90, np.uint8)).points["light"].trusted


@pytest.mark.parametrize("decor", ["a dark oak desk lit by a candle", "a grassy hillside at midday"])
def test_the_light_moves_the_same_way_on_every_run(decor: str) -> None:
    inputs = SceneInputs(
        recipe="lit_object", framing="close_up", frames=30, fps=30, trigger=None,
        images={"lit_object": _picture()}, decor_text=decor, light=(0.0, 0.4),
    )  # fmt: skip
    first, second = renderer(inputs), renderer(inputs)
    assert np.array_equal(first(12), second(12))
    assert not np.array_equal(first(3), first(15))
