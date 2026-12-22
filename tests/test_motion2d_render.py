"""The 2D engine renders the plan types into segments (#180): recipes, segments, cache. No network."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.layers.generator import LayerGenerator, load_marks
from video_pipeline.layers.models import LayerEntry
from video_pipeline.motion2d import ENGINE_VERSION
from video_pipeline.motion2d.recipes import RECIPES, SceneInputs, renderer
from video_pipeline.motion2d.render import is_2d, two_d_scenes
from video_pipeline.motion2d.table import CANVAS, cover
from video_pipeline.scene2d_choices import Choices, SceneChoice, load_choices, save_choices
from video_pipeline.scene_render import SEGMENTS_DIR, SegmentsIndex, load_inputs, render_scene
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.visuals import load_script

from . import test_layers_drawings as d
from .conftest import make_tone, requires_ffmpeg
from .test_layers import RECIPES as RECIPE_OF_SCENE
from .test_layers import make, make_script, run  # noqa: F401

# --------------------------------------------------------------------------- a whole run drawn by the fake Gemini


def _timeline(script: dict[str, Any], seconds: float = 1.6) -> Timeline:
    scenes: list[SceneTiming] = []
    for i, scene in enumerate(script["scenes"]):
        start = i * seconds
        words = [
            WordTiming(text=w, start=start + 0.2 + 0.2 * n, end=start + 0.35 + 0.2 * n)
            for n, w in enumerate(scene["text"].split())
        ]
        scenes.append(
            SceneTiming(index=i, text=scene["text"], audio_path="", start=start, duration=seconds, words=words)
        )
    return Timeline(voice_engine="edge-tts", scenes=scenes)


def _settings() -> Settings:
    settings = Settings()
    settings.assembler.fps = 10
    settings.assembler.resolution = "216x384"
    settings.clips.enabled = False
    return settings


@pytest.fixture
def drawn(run: tuple[Path, Path]) -> tuple[Settings, Path]:  # noqa: F811
    """A run whose seven scenes (every recipe) have their layer drawings, a voice timeline and a script."""
    run_dir, visuals = run
    script = make_script()
    script["scenes"][1]["staging"]["decor"] = "a snowy village square with nothing in it"
    for i in (3, 6):
        script["scenes"][i]["staging"]["decor"] = "a snowy village square"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    settings = _settings()
    gen, _ = make(settings)
    gen.generate(script, visuals, None, False)
    _timeline(script).save(run_dir / rs.TIMELINE)
    make_tone(run_dir / rs.VOICE, 1.6 * len(script["scenes"]))
    return settings, run_dir


def _frame_count(path: Path) -> int:
    import subprocess

    from video_pipeline.tools import ffprobe

    out = subprocess.run(
        [ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
         "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return int(out.stdout.strip())


def _decode(path: Path) -> list[Any]:
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    return frames


# --------------------------------------------------------------------------- the recipes on drawings


def _inputs(recipe: str, frames: int = 48, **images: Any) -> SceneInputs:
    return SceneInputs(recipe=recipe, frames=frames, fps=30, images=images)


def test_a_drawing_covers_the_whole_frame() -> None:
    assert cover((100, 100, 3), 1.0) == pytest.approx(CANVAS.height / 100)


def test_the_decor_lives_with_a_fixed_seed() -> None:
    inputs = _inputs("living_set", frames=30, decor=d.decor())
    inputs.decor_text = "a snowy village street with roofs"
    a, b = renderer(inputs), renderer(inputs)
    assert np.array_equal(a(7), b(7)), "the same instant gives the same pixels"
    assert not np.array_equal(a(7), a(8)), "the snow falls"


def test_every_recipe_has_a_renderer() -> None:
    assert set(RECIPES) == {"lit_character", "lit_object", "living_set", "living_scene"}
    assert ENGINE_VERSION >= 11


# --------------------------------------------------------------------------- segments


def test_every_drawn_scene_is_a_2d_scene(drawn: tuple[Settings, Path]) -> None:
    _, run_dir = drawn
    assert two_d_scenes(run_dir, 7) == list(range(7))
    assert two_d_scenes(run_dir, 7, {3}) == [0, 1, 2, 4, 5, 6], "a clip wins over the drawing"
    assert is_2d(run_dir, 0, False) and not is_2d(run_dir, 0, True)
    assert not is_2d(run_dir, 9, False)


@pytest.mark.slow
@requires_ffmpeg
def test_each_recipe_renders_its_exact_frames_without_a_frozen_image(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    for i, recipe in enumerate(RECIPE_OF_SCENE):
        segment = render_scene(settings, run_dir, i, inputs)
        assert not segment.reused and segment.path.exists()
        frames = _decode(segment.path)
        assert len(frames) == inputs.frames[i] == _frame_count(segment.path), recipe
        assert frames[0].shape == (384, 216, 3)
        moving = sum(1 for a, b in itertools.pairwise(frames) if not np.array_equal(a, b))
        assert moving >= len(frames) // 2, f"{recipe}: the image is frozen"


@pytest.mark.slow
@requires_ffmpeg
def test_two_renders_of_a_scene_are_byte_identical(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    for i in (0, 1, 3):  # a lit character, a living set and a living scene
        first = render_scene(settings, run_dir, i, inputs, force=True).path.read_bytes()
        second = render_scene(settings, run_dir, i, inputs, force=True).path.read_bytes()
        assert first == second


@pytest.mark.slow
@requires_ffmpeg
def test_changing_the_decor_of_one_scene_redoes_only_that_scene(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    before = [render_scene(settings, run_dir, i, inputs) for i in range(7)]
    again = [render_scene(settings, run_dir, i, inputs) for i in range(7)]
    assert all(s.reused for s in again), "nothing changed: nothing is drawn"
    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][5]["staging"]["decor"] = "a rainy square"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    inputs = load_inputs(settings, run_dir)
    redone = [i for i in range(7) if not render_scene(settings, run_dir, i, inputs).reused]
    assert redone == [5]
    assert before and (run_dir / SEGMENTS_DIR / "index.json").exists()
    assert SegmentsIndex.load(run_dir / SEGMENTS_DIR).scenes["5"].frames == inputs.frames[5]


@pytest.mark.slow
@requires_ffmpeg
def test_a_changed_marks_file_or_drawing_redoes_the_scene(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    render_scene(settings, run_dir, 0, inputs)
    index = LayerGenerator.load_index(run_dir / rs.VISUALS_DIR)
    entry = index.layers["lit:0"]
    layers_dir = run_dir / rs.VISUALS_DIR / "layers"
    marks = load_marks(layers_dir, entry)
    assert marks is not None
    marks.points["light"].y = 0.9
    (layers_dir / (Path(entry.file).stem + ".marks.json")).write_text(marks.model_dump_json(), encoding="utf-8")
    assert not render_scene(settings, run_dir, 0, inputs).reused


@requires_ffmpeg
def test_a_clip_wins_over_the_drawing_and_the_classic_path_is_untouched(
    drawn: tuple[Settings, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    # With a chosen clip the scene is not 2D: the classic path decides (here: its still image).
    inputs.clips[1] = None
    assert not is_2d(run_dir, 1, True)


def test_one_pass_assembly_is_refused_when_a_scene_is_drawn_by_the_2d_engine(
    drawn: tuple[Settings, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.pipeline import Pipeline
    from video_pipeline.run_state import RunState

    settings, run_dir = drawn
    settings.assembler.from_segments = False
    pipeline = Pipeline(settings)
    timeline = Timeline.load(run_dir / rs.TIMELINE)
    monkeypatch.setattr(RunState, "load", classmethod(lambda cls, run_dir: object()))
    monkeypatch.setattr(pipeline, "_full_refresh", lambda *a, **k: (timeline, []))
    monkeypatch.setattr(pipeline, "_step_clips", lambda *a, **k: [None] * 7)
    with pytest.raises(ValueError, match=r"moteur 2D.*from_segments"):
        pipeline._assemble(run_dir, False)


@pytest.mark.slow
def test_the_demo_script_draws_every_recipe() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("demo_motion2d", Path("scripts/demo_motion2d.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for recipe in RECIPES:
        assert recipe in module.ROLES


@pytest.mark.parametrize("retired", ["crowd", "crossing", "closeup", "entrance", "presence"])
def test_a_scene_drawn_for_a_removed_plan_keeps_its_drawings(drawn: tuple[Settings, Path], retired: str) -> None:
    """#296, #382: nothing is deleted or paid; the scene waits for the drawing of its new plan."""
    _, run_dir = drawn
    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    registered = index.scenes["5"]
    registered.recipe = retired
    index.layers["standing:old"] = LayerEntry(key="k", kind="standing", file="standing_old.png", scenes=[5])
    registered.layers = ["standing:old"]
    LayerGenerator.save_index(visuals, index)
    assert not is_2d(run_dir, 5, False)
    assert LayerGenerator.load_index(visuals).layers["standing:old"].kind == "standing", "kept in the index"


def test_a_choice_of_a_removed_plan_falls_back_without_being_rewritten(drawn: tuple[Settings, Path]) -> None:
    _, run_dir = drawn
    visuals = run_dir / rs.VISUALS_DIR
    choices = {"0": "presence", "2": "entrance", "3": "crowd"}
    save_choices(visuals, Choices(scenes={k: SceneChoice(recipe=v) for k, v in choices.items()}))
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    found = LayerGenerator.recipes(load_script(raw), visuals)
    assert found == RECIPE_OF_SCENE
    assert {k: v.recipe for k, v in load_choices(visuals).scenes.items()} == choices
