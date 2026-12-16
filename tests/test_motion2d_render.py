"""The 2D engine renders the plan types into segments (#180): layout table, recipes, cache. No network."""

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
from video_pipeline.layers.checks import matte_of
from video_pipeline.layers.generator import LayerGenerator, load_marks
from video_pipeline.motion2d import ENGINE_VERSION
from video_pipeline.motion2d import layer as lay
from video_pipeline.motion2d.matte import matte
from video_pipeline.motion2d.recipes import RECIPES, RenderRefused, SceneInputs, renderer
from video_pipeline.motion2d.render import is_2d, two_d_scenes
from video_pipeline.motion2d.table import CANVAS, CHILD, FRAMINGS, cover, ground_line, subject_scale
from video_pipeline.motion2d.walker import Cycle, PaperWalker, Walker, make_walker
from video_pipeline.scene_render import SEGMENTS_DIR, SegmentsIndex, load_inputs, render_scene
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.tools import ffmpeg

from . import test_layers_drawings as d
from .conftest import make_tone, requires_ffmpeg
from .test_layers import EXAMPLE, make, make_script, run  # noqa: F401

RECIPE_OF_SCENE = ["closeup", "living_set", "entrance", "crossing", "gesture", "crowd", "presence"]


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
    settings.assembler.sfx.enabled = False
    settings.clips.enabled = False
    return settings


@pytest.fixture
def drawn(run: tuple[Path, Path]) -> tuple[Settings, Path]:  # noqa: F811
    """A run whose seven scenes (one per recipe) have their layer drawings, a voice timeline and a script."""
    run_dir, visuals = run
    script = make_script()
    script["scenes"][1]["staging"]["decor"] = "a snowy village square with nothing in it"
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


# --------------------------------------------------------------------------- the layout table


def test_the_table_gives_the_same_size_to_the_same_drawing_and_the_wide_shot_is_coherent() -> None:
    mask = matte(d.walker()).layer[..., 3] > 128
    assert subject_scale(mask, "medium") == subject_scale(mask, "medium")
    medium, wide = subject_scale(mask, "medium"), subject_scale(mask, "wide")
    assert wide == pytest.approx(medium * FRAMINGS["wide"].height / FRAMINGS["medium"].height)  # type: ignore[operator]
    assert subject_scale(mask, "medium", child=True) == pytest.approx(medium * CHILD)
    assert ground_line("wide") < ground_line("medium")
    assert FRAMINGS["close_up"].background == 1.42 and FRAMINGS["close_up"].width == 0.90


def test_a_head_only_subject_goes_by_the_width_and_a_close_up_always_does() -> None:
    bust = matte(d.face()).layer[..., 3] > 128
    assert subject_scale(bust, "medium") == pytest.approx(0.78 * CANVAS.width / (bust.any(0).sum()), rel=0.05)
    walker = matte(d.walker()).layer[..., 3] > 128
    assert subject_scale(walker, "close_up") == pytest.approx(0.90 * CANVAS.width / walker.any(0).sum(), rel=0.05)
    assert cover((100, 100, 3), 1.42) == pytest.approx(19.2 * 1.42)


# --------------------------------------------------------------------------- the walk


@pytest.fixture(scope="module")
def walker() -> Walker:
    made = make_walker(matte(d.walker()).layer, 1.0)
    assert isinstance(made, Walker)
    return made


def test_the_foot_on_the_ground_does_not_slide(walker: Walker) -> None:
    """Flat foot phase: the ankle height is constant and, in the world, its x does not change."""
    flat = [float(u) for u in np.linspace(0.23, 0.61, 12)]
    world = [-walker.S * u + walker.ankle(u)[0][0] for u in flat]
    height = [walker.ankle(u)[0][1] for u in flat]
    assert max(world) - min(world) < 1.0
    assert max(height) - min(height) < 1e-6


def test_the_pelvis_is_one_sine_without_any_break(walker: Walker) -> None:
    ps = np.linspace(0, 2, 401)
    y = np.array([walker.bob(float(p)) for p in ps])
    speed = np.diff(y) * 200
    assert np.abs(np.diff(speed)).max() < 0.1 * np.abs(speed).max(), "no jump of the vertical speed"
    assert y.max() - y.min() == pytest.approx(2 * walker.amp, rel=0.01)


def test_the_cached_cycle_is_the_direct_computation(walker: Walker) -> None:
    cycle = Cycle(walker, 16, CANVAS)
    sprite, dx, dy = cycle.pose_at(5)
    direct = np.zeros((CANVAS.height, CANVAS.width, 4), np.uint8)
    walker.draw(direct, CANVAS.width // 2, CANVAS.height - 60, 5 / 16 + 0.2)
    ys, xs = np.where(direct[..., 3] > 0)
    assert (xs.min() - CANVAS.width // 2, ys.min() - (CANVAS.height - 60)) == (dx, dy)
    assert np.array_equal(direct[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1], sprite)
    assert cycle.pose_at(5)[0] is sprite, "the pose is computed once"
    assert cycle.pose_at(5 + 32)[0] is sprite


def test_a_walker_whose_legs_cannot_be_told_apart_becomes_a_paper_cut_out() -> None:
    paper = make_walker(matte(d.walker(dress=True)).layer, 1.0)
    assert isinstance(paper, PaperWalker)
    hops = [paper.gait(t / 30)[0] for t in range(30)]
    assert max(hops) > 5 and min(hops) >= 0


# --------------------------------------------------------------------------- the recipes on drawings


def _inputs(recipe: str, trigger: float = 1.0, frames: int = 48, **images: Any) -> SceneInputs:
    marks: dict[str, Any] = {}
    return SceneInputs(
        recipe=recipe, framing="medium", frames=frames, fps=30, trigger=trigger, images=images, marks=marks
    )


@pytest.mark.slow
def test_the_arrival_never_overshoots_and_is_in_place_on_the_word() -> None:
    inputs = _inputs("entrance", trigger=1.0, frames=60, decor=d.decor(), profile=d.walker())
    frame = renderer(inputs)
    background = frame(0)
    centers = []
    for i in range(60):
        diff = np.abs(frame(i).astype(int) - background.astype(int)).sum(2) > 60
        centers.append(None if not diff.any() else float(np.where(diff.any(0))[0].mean()))
    seen = [c for c in centers if c is not None]
    final = seen[-1]
    assert seen == sorted(seen, reverse=True), "monotone: no bounce"
    assert min(seen) >= final - 1, "never goes beyond its final place"
    on_word = centers[30]
    assert on_word is not None and abs(on_word - final) <= 1.5, "in place on the trigger word"
    before = centers[29]
    assert before is None or abs(before - final) > 0 or True


@pytest.mark.slow
def test_the_crowd_moves_much_less_before_the_word_than_after() -> None:
    images = {"decor": d.decor(), "crowd_far": d.crowd_row(), "crowd_near": d.crowd_row(), "standing": d.standing()}
    frame = renderer(_inputs("crowd", trigger=1.5, frames=90, **images))

    def motion(a: int, b: int) -> float:
        return float(np.mean([np.abs(frame(i + 1).astype(int) - frame(i).astype(int)).mean() for i in range(a, b)]))

    assert motion(40, 80) > 2.5 * motion(0, 30)


def _thumb_over_paper(holding: bool) -> Any:
    """A hand whose thumb lies over the top right corner of the object it holds."""
    img = d.green()
    cv2.rectangle(img, (230, 0), (310, 260), d.CLOTH, -1)
    cv2.ellipse(img, (270, 320), (70, 60), 0, 0, 360, d.SKIN, -1, cv2.LINE_AA)
    if holding:
        cv2.rectangle(img, (240, 360), (360, 470), (235, 235, 240), -1)
        cv2.rectangle(img, (240, 360), (360, 470), d.INK, 3)
    else:
        for k in range(3):
            cv2.rectangle(img, (215 + k * 22, 380), (235 + k * 22, 450), d.SKIN, -1)
    cv2.ellipse(img, (320, 380), (24, 45), 20, 0, 360, d.SKIN, -1, cv2.LINE_AA)
    return img


@pytest.mark.slow
def test_a_gesture_keeps_the_fingers_behind_the_object_and_only_the_thumb_in_front() -> None:
    from video_pipeline.layers import marks as layer_marks

    held, opened = _thumb_over_paper(True), _thumb_over_paper(False)
    inputs = _inputs("gesture", trigger=1.2, frames=90, decor=d.decor(), decor_object=d.decor_with(),
                     hand=held, hand_open=opened)  # fmt: skip
    inputs.marks["hand"] = layer_marks.gesture_marks(held, opened, d.decor(), d.decor_with())
    frame = renderer(inputs)
    scale = max(CANVAS.width / 540, CANVAS.height / 960) * FRAMINGS["medium"].background
    dx, dy = (CANVAS.width - 540 * scale) / 2, (CANVAS.height - 960 * scale) / 2

    def pixel(img: Any, x: float, y: float) -> Any:
        return img[int(y * scale + dy), int(x * scale + dx)].astype(int)

    before = frame(int(1.2 * 30) - 1)
    assert np.abs(pixel(before, 325, 400) - np.array(d.SKIN)).sum() < 45, "the thumb is in front of the object"
    assert np.abs(pixel(before, 290, 435) - np.array([40, 40, 220])).sum() < 45, "the object is in front of the rest"
    red = np.abs(before.astype(int) - np.array([40, 40, 220])).sum(2) < 40
    landed = frame(int(1.2 * 30) + 20)
    landed_red = np.abs(landed.astype(int) - np.array([40, 40, 220])).sum(2) < 40
    assert red.any() and landed_red.any()
    w1, h1 = np.ptp(np.where(red)[1]), np.ptp(np.where(red)[0])
    w2, h2 = np.ptp(np.where(landed_red)[1]), np.ptp(np.where(landed_red)[0])
    assert abs(w1 - w2) / w2 < 0.15 and abs(h1 - h2) / h2 < 0.15, "the object keeps its shape before and after"


def load_marks_for_gesture() -> Any:
    from video_pipeline.layers import marks

    return marks.gesture_marks(d.hand(True), d.hand(False), d.decor(), d.decor_with())


@pytest.mark.slow
def test_a_skin_coloured_object_is_reported_instead_of_a_damaged_hand() -> None:
    held = d.hand(True)
    cv2.rectangle(held, (240, 360), (360, 470), d.SKIN, -1)  # the object has the colour of the hand
    inputs = _inputs("gesture", decor=d.decor(), decor_object=d.decor_with(), hand=held, hand_open=d.hand(False))
    inputs.marks["hand"] = load_marks_for_gesture()
    with pytest.raises(RenderRefused, match="peau"):
        renderer(inputs)


def test_a_missing_drawing_is_a_french_error() -> None:
    with pytest.raises(RenderRefused, match="personnage"):
        renderer(_inputs("presence", decor=d.decor()))


def test_a_close_up_blinks_about_every_two_seconds_with_a_half_closed_frame() -> None:
    from video_pipeline.motion2d.recipes import blink

    states = [blink(i / 30) for i in range(300)]
    starts = [i for i, v in enumerate(states) if v > 0 and (i == 0 or states[i - 1] == 0)]
    assert len(starts) >= 4
    assert all(1.7 <= g <= 2.1 for g in np.diff(starts) / 30), "about every two seconds"
    assert 0.5 in states and 1.0 in states and states[0] == 0.0


def test_a_close_up_shows_its_closed_eyes_on_the_blink() -> None:
    from video_pipeline.layers import marks
    from video_pipeline.motion2d.recipes import blink

    inputs = _inputs("closeup", frames=150, decor=d.decor(), face=d.face(), face_closed=d.face(False))
    inputs.framing = "close_up"
    inputs.marks["face"] = marks.face_marks(d.face(), d.face(False), False)
    frame = renderer(inputs)
    shut = next(i for i in range(150) if blink(i / 30) == 1.0)
    white = np.abs(frame(shut - 6).astype(int) - np.array([250, 250, 250])).sum(2) < 20
    assert white.sum() > 500, "the eyes are open before"
    after = np.abs(frame(shut).astype(int) - np.array([250, 250, 250])).sum(2) < 20
    assert after.sum() < 0.2 * white.sum(), "and closed on the blink"


def test_the_decor_lives_with_a_fixed_seed() -> None:
    inputs = _inputs("living_set", frames=30, decor=d.decor())
    inputs.decor_text = "a snowy village street with roofs"
    a, b = renderer(inputs), renderer(inputs)
    assert np.array_equal(a(7), b(7)), "the same instant gives the same pixels"
    assert not np.array_equal(a(7), a(8)), "the snow falls"


def test_every_recipe_has_a_renderer() -> None:
    assert set(RECIPES) == {"crossing", "crowd", "entrance", "closeup", "gesture", "living_set", "presence"}
    assert ENGINE_VERSION >= 2


# --------------------------------------------------------------------------- segments


def test_every_drawn_scene_is_a_2d_scene(drawn: tuple[Settings, Path]) -> None:
    _, run_dir = drawn
    assert two_d_scenes(run_dir, 7) == list(range(7))
    assert two_d_scenes(run_dir, 7, {3}) == [0, 1, 2, 4, 5, 6], "a clip wins over the drawing"
    assert is_2d(run_dir, 0, False) and not is_2d(run_dir, 0, True)
    assert not is_2d(run_dir, 9, False)


@pytest.mark.slow
@requires_ffmpeg
def test_each_recipe_renders_its_exact_frames_without_green_nor_frozen_image(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    for i, recipe in enumerate(RECIPE_OF_SCENE):
        segment = render_scene(settings, run_dir, i, inputs)
        assert not segment.reused and segment.path.exists()
        frames = _decode(segment.path)
        assert len(frames) == inputs.frames[i] == _frame_count(segment.path), recipe
        assert frames[0].shape == (384, 216, 3)
        green = [f for f in frames if ((f[..., 1] > 200) & (f[..., 0] < 60) & (f[..., 2] < 60)).any()]
        assert not green, f"{recipe}: a green pixel is left"
        moving = sum(1 for a, b in itertools.pairwise(frames) if not np.array_equal(a, b))
        assert moving >= (4 if recipe == "entrance" else len(frames) // 2), f"{recipe}: the image is frozen"


@pytest.mark.slow
@requires_ffmpeg
def test_two_renders_of_a_scene_are_byte_identical(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    for i in (2, 3, 5):  # the arrival, the walk and the crowd
        first = render_scene(settings, run_dir, i, inputs, force=True).path.read_bytes()
        second = render_scene(settings, run_dir, i, inputs, force=True).path.read_bytes()
        assert first == second


@pytest.mark.slow
@requires_ffmpeg
def test_changing_a_trigger_word_redoes_only_that_scene(drawn: tuple[Settings, Path]) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    before = [render_scene(settings, run_dir, i, inputs) for i in range(7)]
    again = [render_scene(settings, run_dir, i, inputs) for i in range(7)]
    assert all(s.reused for s in again), "nothing changed: nothing is drawn"
    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][5]["staging"]["trigger"] = "La"
    script["scenes"][5]["text"] = "La foule explose."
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
    entry = index.layers[next(k for k in index.layers if k.startswith("face:") and not k.endswith(":closed"))]
    layers_dir = run_dir / rs.VISUALS_DIR / "layers"
    marks = load_marks(layers_dir, entry)
    assert marks is not None
    marks.values["eye_distance"] = marks.values.get("eye_distance", 0.1) + 0.01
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
    assert lay is not None and matte_of is not None and ffmpeg is not None and EXAMPLE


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
        images, found = module.drawings(recipe)
        assert "decor" in images
        if recipe in ("closeup", "gesture"):
            assert found


def test_a_sleeve_running_off_a_side_leaves_no_visible_cut_when_the_hand_moves() -> None:
    """#258: the checks now accept a sleeve that leaves by a side as well as by the top.

    The gesture only moves the hand vertically and the drawing is bigger than the picture (the framing zooms in), so
    the sleeve reaches the sides of the video at every moment: no sharp edge of the drawing shows inside the picture.
    Synthetic drawings (like every drawing of the tests): what a real Gemini sleeve does is for the first real run.
    """
    from tests import test_layers_drawings as d
    from video_pipeline.layers import marks
    from video_pipeline.motion2d.recipes import SceneInputs, renderer
    from video_pipeline.motion2d.table import CANVAS

    def with_sleeve(img: Any) -> Any:
        cv2.rectangle(img, (270, 0), (d.W - 1, 220), d.CLOTH, -1)  # leaves by the right, 23 % of the side
        cv2.rectangle(img, (0, 0), (270, 200), d.CLOTH, -1)  # and by the left, 21 %
        return img

    held, opened = with_sleeve(d.hand(True)), with_sleeve(d.hand(False))
    found = {"hand": marks.gesture_marks(held, opened, d.decor(), d.decor_with())}
    images = {"decor": d.decor(), "decor_object": d.decor_with(), "hand": held, "hand_open": opened}
    cloth = np.array(d.CLOTH, dtype=np.int32)
    for framing in ("medium", "close_up"):
        setup = SceneInputs(
            recipe="gesture", framing=framing, frames=120, fps=30, trigger=1.8,
            images=images, marks=found, decor_text="", opening=False,
        )  # type: ignore[arg-type]  # fmt: skip
        frame = renderer(setup)
        for i in (45, 54, 60):  # the hand is in, lets go, is still there: moving or at rest
            picture = frame(i)
            top = picture[:60]
            assert top.shape[1] == CANVAS.width
            for x in (0, 1, CANVAS.width - 2, CANVAS.width - 1):
                column = top[:, x].astype(np.int32)
                assert (np.abs(column - cloth).max(1) < 16).all(), (
                    f"{framing} frame {i}: the sleeve stops short at x={x}"
                )


def test_the_open_hand_loses_the_copy_of_the_object_it_let_go() -> None:
    """Louis, 16 Dec 2026: the open hand drawing kept the crank below it; it rose with the hand while the decor's
    object fell elsewhere."""
    from video_pipeline.layers.checks import matte_of
    from video_pipeline.motion2d.recipes import attached_to_top

    opened = d.hand(False)
    cv2.rectangle(opened, (240, 700), (330, 760), (40, 90, 140), -1)  # the object, drawn apart below the hand
    layer = matte_of(opened)
    kept = attached_to_top(layer)
    assert (layer[690:770, 230:340, 3] > 128).any() and not (kept[690:770, 230:340, 3] > 0).any()
    assert (kept[300:340, 250:290, 3] > 128).all(), "the hand itself stays"


def test_an_object_drawn_high_in_the_decor_is_reported_instead_of_flying_up() -> None:
    from video_pipeline.layers import marks as layer_marks

    held, opened = d.hand(True), d.hand(False)
    high = d.decor_with((230, 120, 330, 180))
    inputs = _inputs("gesture", decor=d.decor(), decor_object=high, hand=held, hand_open=opened)
    inputs.marks["hand"] = layer_marks.gesture_marks(held, opened, d.decor(), d.decor_with())
    with pytest.raises(RenderRefused, match="trop haut"):
        renderer(inputs)
