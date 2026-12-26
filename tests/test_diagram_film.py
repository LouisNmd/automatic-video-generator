"""The world, its camera and the « schéma animé » montage (#513)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from tests.conftest import requires_ffmpeg
from tests.fixtures.diagram_drawings import DIAGRAM, THEMES, Story
from video_pipeline.core.config import Settings
from video_pipeline.core.diagram_plan import DiagramPlan, SceneSighting, Thing
from video_pipeline.core.hashing import sha256_file
from video_pipeline.core.tools import ffmpeg, ffprobe
from video_pipeline.engines.diagram.camera import single_thread
from video_pipeline.engines.diagram.checks import off_screen
from video_pipeline.engines.diagram.film import cover, load_film, recentred
from video_pipeline.engines.diagram.route import caption_tops, column_count, dives
from video_pipeline.engines.diagram.world import World, WorldInputs
from video_pipeline.engines.montage.diagram_segments import DiagramInputs
from video_pipeline.engines.montage.inputs import load_inputs
from video_pipeline.engines.montage.preview_state import PreviewState
from video_pipeline.engines.montage.scene_render import assemble_from_segments, render_scene
from video_pipeline.workflow.fingerprints import edit_fingerprint

#: The reference was measured with OpenCV 5.0; another version draws text a few pixels wider, which moves labels and
#: so the framing of the camera a little.
_EXACT = cv2.__version__.startswith("5.0")
STORIES = ["newton", "darwin", "tartaglia"]


def _world(story: Story, plan: DiagramPlan | None = None) -> World:
    tops = [scene["bas_sous_titres"] for scene in story.expected["scenes"]]
    return World(
        WorldInputs(plan or story.plan, story.sightings, story.drawings, story.timeline.scenes, tops, story.cast)
    )


def _near(mine: Any, expected: Any, tolerance: float) -> bool:
    return bool(np.all(np.abs(np.subtract(mine, expected)) <= tolerance))


@pytest.mark.slow
@pytest.mark.parametrize("name", STORIES)
def test_the_world_is_the_one_of_the_reference(name: str) -> None:
    story = Story(name)
    world, expected = _world(story), story.expected
    pixels, zoom = (1, 0.002) if _EXACT else (16, 0.03)
    assert world.theme == THEMES[expected["theme"]]
    assert column_count(len(world.blocks)) == expected["colonnes"]
    assert {str(k): v for k, v in world.dives.items()} == expected["plongees"]
    assert world.overview_at == pytest.approx(expected["plan_ensemble"], abs=0.01)
    for i, scene in enumerate(expected["scenes"]):
        assert _near(world.positions[i], scene["position"], 1)
        assert world.tilts[i] == pytest.approx(scene["rotation"], abs=0.001)
        frames = range(round(world.cuts[i] * 30), round(world.cuts[i + 1] * 30))
        assert world.shown_during(frames) == scene["dependances"], f"{name} scène {i + 1}"
    for number, *pose in expected["camera"]:
        mine = world.camera.pose(number / 30)
        assert _near(mine[:2], pose[:2], pixels), f"{name} image {number}"
        assert _near(mine[2:], pose[2:], zoom), f"{name} image {number}"
    for link, wanted in zip(world.links, expected["fleches"], strict=True):
        assert _near(link.points[0], wanted["de"], pixels) and _near(link.points[-1], wanted["a"], pixels)
        assert bool(link.word) == wanted["mot"] and link.cut == pytest.approx(wanted["t"], abs=0.01)


@pytest.mark.slow
@pytest.mark.parametrize("name", STORIES)
def test_no_label_is_hidden_or_out_of_frame(name: str) -> None:
    assert off_screen(_world(Story(name))) == []


@pytest.mark.slow
def test_the_frames_are_those_of_the_reference_board() -> None:
    """Two images per scene of the first eight, at a quarter size, against the prototype's (time stamps aside)."""
    world = _world(Story("newton"))
    board = cv2.imread(str(DIAGRAM / "newton" / "board.jpg"))
    instants = [t for i in range(8) for t in (world.cuts[i] + 0.4, world.cuts[i + 1] - 0.45)]
    differences = []
    with single_thread():
        for place, t in enumerate(instants):
            small = cv2.resize(world.frame(round(t * 30)), (270, 480), interpolation=cv2.INTER_AREA)
            x, y = (place % 8) * 270, (place // 8) * 480
            gap = np.abs(board[y + 24 : y + 480, x : x + 270].astype(int) - small[24:].astype(int))
            differences.append(gap.mean())
    assert np.mean(differences) < (2.0 if _EXACT else 2.5)


@pytest.mark.slow
def test_a_frame_is_a_pure_function_of_its_instant() -> None:
    story = Story("newton")
    world = _world(story)
    cut = round(world.cuts[1] * 30)  # the dive into the second scene, then a travel
    numbers = [cut - 8, cut, cut + 6, round(world.cuts[2] * 30), 10]
    forward = {n: world.frame(n) for n in numbers}
    other = _world(story)
    for n in reversed(numbers):
        assert np.array_equal(other.frame(n), forward[n]), n


def test_captions_set_the_lowest_label_of_each_scene() -> None:
    style = "Style: Default,Titan One,66,a,b,c,d,0,0,0,0,100,100,0,0,1,6,2,2,60,60,650,1"
    lines = [
        style,
        "Dialogue: 0,0:00:00.10,0:00:01.00,Default,,0,0,0,,UN MOT",
        "Dialogue: 0,0:00:02.10,0:00:03.00,Default,,0,0,0,,DEUX\\NLIGNES",
    ]
    tops = caption_tops("\n".join(lines), [0.0, 2.0, 4.0, 6.0])
    assert tops == pytest.approx([1920 - 650 - 66 - 9.9 - 6 - 36, 1920 - 650 - 132 - 9.9 - 6 - 36, 1136])
    assert caption_tops("", [0.0, 1.0]) == [1136]


def test_a_dive_needs_the_same_object_no_word_and_room_since_the_last() -> None:
    objects = ["a", "a", "a", "a", "a", "b"]
    assert dives(objects, [""] * 6) == {1: "a", 4: "a"}
    assert dives(objects, ["DONC", "", "", "DONC", "", ""]) == {2: "a"}


def test_a_drawing_that_is_not_9_16_is_cut_and_its_boxes_follow() -> None:
    image, kept = cover(np.zeros((1920, 1920, 3), np.uint8))
    assert image.shape == (1920, 1080, 3)
    seen = SceneSighting(objects=[Thing(name="bord", box=(0, 0, 100, 100))], heads=[(400, 100, 600, 300)])
    moved = recentred(seen, kept)
    assert moved.objects == []  # cut away
    assert moved.heads == [(322, 100, 678, 300)]


def _short_run(run_dir: Path, count: int, planned: bool = True, seconds: float | None = None) -> Path:
    """The first ``count`` scenes of a story as a run, with a silent voice."""
    story = Story("newton")
    source = DIAGRAM / "newton"
    (run_dir / "visuals").mkdir(parents=True)
    script = json.loads((source / "script.json").read_text(encoding="utf-8"))
    script["scenes"] = script["scenes"][:count]
    timeline = json.loads((source / "timeline.json").read_text(encoding="utf-8"))
    timeline["scenes"] = timeline["scenes"][:count]
    if seconds:
        for i, scene in enumerate(timeline["scenes"]):
            scene.update(start=i * seconds, duration=seconds, words=[])
    (run_dir / "script.json").write_text(json.dumps(script), encoding="utf-8")
    (run_dir / "timeline.json").write_text(json.dumps(timeline), encoding="utf-8")
    header = "Style: Default,Titan One,66,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,6,2,2"
    (run_dir / "captions.ass").write_text(
        "[Script Info]\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
        "PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{header},60,60,650,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\nDialogue: 0,0:00:00.10,0:00:00.90,Default,,0,0,0,,UN MOT\n",
        encoding="utf-8",
    )
    if planned:
        (run_dir / "diagram").mkdir()
        shutil.copy(source / "plan.json", run_dir / "diagram" / "plan.json")
        shutil.copy(source / "sightings.json", run_dir / "diagram" / "sightings.json")
    for i in range(count):
        cv2.imwrite(str(run_dir / "visuals" / f"scene_{i:02d}.png"), story.drawings[i])
    if planned:  # boxes are only used with the drawing they were read on; PNG bytes differ between OpenCV builds
        digests = {str(i): sha256_file(run_dir / "visuals" / f"scene_{i:02d}.png") for i in range(count)}
        _edit(
            run_dir / "diagram" / "sightings.json",
            lambda d: [d["scenes"][key].update(drawing=sha) for key, sha in digests.items() if key in d["scenes"]],
        )
    duration = sum(scene["duration"] for scene in timeline["scenes"])
    subprocess.run(
        [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=duration={duration}", str(run_dir / "voice.mp3")],
        check=True,
    )
    return run_dir


def _keys(run_dir: Path, settings: Settings) -> list[str]:
    inputs = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), render_scene)
    return [inputs.key(i) for i in range(inputs.render.count)]


def _edit(path: Path, change: Any) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.mark.slow
@requires_ffmpeg
def test_a_key_changes_with_what_the_scene_shows_and_only_then(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 8), Settings()
    before = _keys(run_dir, settings)
    assert _keys(run_dir, settings) == before
    film = load_film(run_dir)
    inputs = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), render_scene)
    shown = [film.world.shown_during(inputs.frame_range(i)) for i in range(8)]

    drawing = run_dir / "visuals" / "scene_06.png"
    original = drawing.read_bytes()
    image = cv2.imread(str(drawing))
    image[:40, :40] = 0
    cv2.imwrite(str(drawing), image)
    after = _keys(run_dir, settings)
    assert [a != b for a, b in zip(before, after, strict=True)] == [6 in seen for seen in shown]
    drawing.write_bytes(original)

    changes = {
        "diagram/plan.json": lambda d: d["scenes"]["0"]["sheet"].update(text="AUTRE CHOSE"),
        "diagram/sightings.json": lambda d: d["scenes"]["0"]["heads"].__setitem__(0, [100, 100, 300, 300]),
        "timeline.json": lambda d: d["scenes"][0]["words"][0].update(start=0.2),
    }
    for name, change in changes.items():
        kept = (run_dir / name).read_text(encoding="utf-8")
        _edit(run_dir / name, change)
        assert _keys(run_dir, settings)[0] != before[0], name
        (run_dir / name).write_text(kept, encoding="utf-8")
    captions = run_dir / "captions.ass"
    captions.write_text(captions.read_text(encoding="utf-8").replace("Titan One,66", "Titan One,90"), "utf-8")
    assert _keys(run_dir, settings)[0] != before[0]


def _detected(video: Path, video_filter: str, marker: str) -> list[str]:
    command = [ffmpeg(), "-v", "info", "-i", str(video), "-vf", video_filter, "-an", "-f", "null", "-"]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    return [line for line in result.stderr.splitlines() if marker in line]


@pytest.mark.slow
@requires_ffmpeg
@pytest.mark.parametrize("planned", [True, False])
def test_the_video_has_no_cut_no_freeze_and_every_frame(tmp_path: Path, planned: bool) -> None:
    """Without any plan too: a plain picture per scene and arrows without a word."""
    run_dir, settings = _short_run(tmp_path / "run", 3, planned), Settings()
    assemble_from_segments(settings, run_dir, run_dir / "final.mp4")
    video = run_dir / "final.mp4"
    assert _detected(video, "select='gt(scene,0.25)',showinfo", "pts_time") == []
    assert _detected(video, "freezedetect=n=-60dB:d=0.4", "freeze_start") == []
    assert _detected(video, "blackdetect=d=0.03", "black_start") == []
    probe = [ffprobe(), "-v", "error", "-select_streams", "v", "-count_frames", "-show_entries"]
    counted = subprocess.run(
        [*probe, "stream=nb_read_frames", "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True
    )
    duration = sum(scene.duration for scene in load_inputs(settings, run_dir).timeline.scenes)
    assert int(counted.stdout.strip()) == round(duration * settings.assembler.fps)
    if not planned:
        film = load_film(run_dir)
        assert len(film.reasons) == 3 and not any(link.word for link in film.world.links)
    made = {p.name: p.stat().st_mtime_ns for p in (run_dir / "segments").glob("diagram_*.mp4")}
    assemble_from_segments(settings, run_dir, video)
    assert {p.name: p.stat().st_mtime_ns for p in (run_dir / "segments").glob("diagram_*.mp4")} == made


@pytest.mark.slow
@requires_ffmpeg
@pytest.mark.parametrize(("count", "seconds"), [(1, 0.8), (2, 0.6), (3, 2.0)])
def test_very_short_videos_can_be_drawn(tmp_path: Path, count: int, seconds: float) -> None:
    world = load_film(_short_run(tmp_path / "run", count, seconds=seconds)).world
    for number in range(0, round(count * seconds * 30), 6):
        assert world.frame(number).any()


@requires_ffmpeg
def test_the_plan_enters_the_fingerprints_of_a_video_the_montage_made(tmp_path: Path) -> None:
    """A video of the removed montage keeps its fingerprint: the plan counts once the diagram assembled it (#517)."""
    run_dir, settings = _short_run(tmp_path / "run", 2), Settings()
    old = edit_fingerprint(run_dir, settings)
    preview = PreviewState(settings, run_dir).fingerprint(0)
    assert preview is not None
    (run_dir / "segments").mkdir(exist_ok=True)
    (run_dir / "segments" / "concat.txt").write_text("file 'scene_00.mp4'\n", encoding="utf-8")
    _edit(run_dir / "diagram" / "plan.json", lambda d: d["scenes"]["0"]["sheet"].update(text="AUTRE"))
    assert edit_fingerprint(run_dir, settings) == old
    assert PreviewState(settings, run_dir).fingerprint(0) != preview

    (run_dir / "segments" / "concat.txt").write_text("file 'diagram_00.mp4'\n", encoding="utf-8")
    new = edit_fingerprint(run_dir, settings)
    assert new != old
    _edit(run_dir / "diagram" / "plan.json", lambda d: d["scenes"]["0"]["sheet"].update(text="ENCORE"))
    assert edit_fingerprint(run_dir, settings) != new
