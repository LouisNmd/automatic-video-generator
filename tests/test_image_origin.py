"""Where the image of a scene comes from (#507): generated, dropped, put back or archive, in old videos too."""

# ruff: noqa: F811  (the fixture ``run`` of the drawings)
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("cv2")

from video_pipeline.app.run_detail import build_detail
from video_pipeline.core.config import Settings
from video_pipeline.core.hashing import sha256_file
from video_pipeline.core.scene2d_choices import Choices, SceneChoice, save_choices
from video_pipeline.engines.images.layers import analysis
from video_pipeline.engines.images.layers.scene_files import merge_scene
from video_pipeline.engines.images.origin import drawings_of, image_source
from video_pipeline.engines.images.visuals import KeyframeGenerator, history
from video_pipeline.engines.images.visuals.models import GENERATED, MANUAL, ImageEntry
from video_pipeline.workflow import editing

from . import test_layers_drawings as d
from .test_layers import _old_run, make, make_script, run  # noqa: F401

SCENE = 3


def _source(visuals: Path, scene: int = SCENE) -> str:
    entry = KeyframeGenerator.load_index(visuals).scenes.get(str(scene))
    return image_source(visuals / f"scene_{scene:02d}.png", entry, drawings_of(visuals, scene))


def _forget(visuals: Path, scene: int = SCENE) -> None:
    index = KeyframeGenerator.load_index(visuals)
    index.scenes.pop(str(scene), None)
    KeyframeGenerator.save_index(visuals, index)


def _still_to_draw(visuals: Path, script: dict[str, object]) -> bool:
    save_choices(visuals, Choices(scenes={str(SCENE): SceneChoice(mode="still")}))
    return SCENE in KeyframeGenerator(Settings()).plan(script, visuals)[1]


@pytest.mark.slow
def test_a_drawing_of_an_old_video_the_index_does_not_know_is_generated(run: tuple[Path, Path]) -> None:
    _, visuals = run
    make()[0].generate(make_script(), visuals)
    _forget(visuals)
    assert _source(visuals) == "generated"
    analysis.save_png(visuals / "scene_03.png", d.decor(6))  # the person's own, dropped in the folder
    assert _source(visuals) == "dropped"


@pytest.mark.slow
def test_a_version_put_back_says_so_and_stays_so(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, _ = make()
    gen.generate(make_script(), visuals)
    gen.generate(make_script(), visuals, redraw={"scene:3"})
    stem = visuals / "scene_03"
    index = KeyframeGenerator.load_index(visuals)
    version = history.versions(visuals, stem)[0]
    index.scenes["3"] = history.restore(visuals, stem, version.id, index.scenes["3"])
    KeyframeGenerator.save_index(visuals, index)
    gen.sync_scene(make_script(), visuals, SCENE)
    assert _source(visuals) == "restored"
    assert not _still_to_draw(visuals, make_script()) and _source(visuals) == "restored"
    # The other images are written as before.
    assert "restored" not in ImageEntry(key="k", file="f").model_dump()


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["2d", "still"])
def test_putting_an_old_video_together_keeps_a_generated_drawing_generated(run: tuple[Path, Path], mode: str) -> None:
    _, visuals = run
    _old_run(visuals, in_place=6)
    (visuals / "scene_03.png").unlink()  # only the 2D drawing, as a video of before
    save_choices(visuals, Choices(scenes={"3": SceneChoice(mode=mode)}))
    key = KeyframeGenerator(Settings()).key_of(make_script(), visuals, SCENE)
    merge_scene(visuals, SCENE, lambda: key)
    entry = KeyframeGenerator.load_index(visuals).scenes["3"]
    assert entry.kind == GENERATED and entry.key == key and _source(visuals) == "generated"
    # Nothing paid becomes « à refaire »; a new text draws it again.
    assert not _still_to_draw(visuals, make_script())
    changed = make_script()
    changed["scenes"][SCENE]["shot"]["frame"] = "another picture"
    assert _still_to_draw(visuals, changed)


@pytest.mark.slow
def test_a_video_already_marked_by_mistake_is_said_generated_and_repaired_before_the_script_changes(
    run: tuple[Path, Path],
) -> None:
    run_dir, visuals = run
    make()[0].generate(make_script(), visuals)
    index = KeyframeGenerator.load_index(visuals)
    image = visuals / "scene_03.png"
    index.scenes["3"] = ImageEntry(key="", file=image.name, kind=MANUAL, sha256=sha256_file(image))
    KeyframeGenerator.save_index(visuals, index)
    (run_dir / "script.json").write_text(json.dumps(make_script()), encoding="utf-8")
    assert _source(visuals) == "generated"
    assert build_detail(run_dir, Settings()).scenes[SCENE].image_kind == "generated"
    assert KeyframeGenerator.load_index(visuals).scenes["3"].kind == MANUAL, "looking writes nothing"

    editing._mark_generated(run_dir, Settings())
    entry = KeyframeGenerator.load_index(visuals).scenes["3"]
    assert entry.kind == GENERATED and entry.key and not _still_to_draw(visuals, make_script())


@pytest.mark.slow
def test_an_image_of_the_person_is_never_repaired(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, _ = make()
    gen.generate(make_script(), visuals)
    analysis.save_png(visuals / "scene_03.png", d.decor(6))
    gen.sync_scene(make_script(), visuals, SCENE)
    editing._mark_generated(run_dir, Settings())
    assert _source(visuals) == "dropped" and not _still_to_draw(visuals, make_script())
