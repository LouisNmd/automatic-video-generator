"""The page says when the assembled video no longer shows the pictures of the video (#504)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.run_files import scene_image
from video_pipeline.core.run_state import RunState
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.montage.scene_render import assemble_from_segments
from video_pipeline.workflow import assembled

from .conftest import make_color_image, requires_ffmpeg
from .test_scene_render import _run, _settings

WITNESS = Path(__file__).parent / "fixtures" / "run_temoin" / "20261201_100000_temoin"


def _assembled_run(tmp_path: Path) -> tuple[Settings, Path]:
    run_dir = tmp_path / "run"
    shutil.copytree(WITNESS, run_dir)
    (run_dir / rs.FINAL).write_bytes(b"video")
    settings = Settings()
    state = RunState.load(run_dir)
    assembled.record(run_dir, settings, state)
    state.edit_fingerprint = ""
    state.save(run_dir)
    return settings, run_dir


def _image(run_dir: Path, index: int) -> Path:
    found = scene_image(run_dir / rs.VISUALS_DIR, index)
    assert found is not None
    return found


def test_a_changed_picture_is_named_and_going_back_clears_it(tmp_path: Path) -> None:
    settings, run_dir = _assembled_run(tmp_path)
    assert assembled.why_outdated(run_dir, settings) == ([], None)
    image = _image(run_dir, 3)
    before = image.read_bytes()
    image.write_bytes(before + b"another picture")
    scenes, reason = assembled.why_outdated(run_dir, settings)
    assert scenes == [3] and reason == (
        "L'image de la scène 4 a changé depuis l'assemblage : réassemblez pour la voir dans la vidéo."
    )
    image.write_bytes(before)
    assert assembled.why_outdated(run_dir, settings) == ([], None)
    for index in (0, 6):
        _image(run_dir, index).write_bytes(b"other")
    assert assembled.why_outdated(run_dir, settings)[1].startswith("Les images des scènes 1 et 7 ont changé")  # type: ignore[union-attr]


def test_a_redone_voice_is_said(tmp_path: Path) -> None:
    settings, run_dir = _assembled_run(tmp_path)
    (run_dir / rs.VOICE).write_bytes(b"another voice")
    assert assembled.why_outdated(run_dir, settings) == (
        [],
        "La voix a changé depuis l'assemblage : réassemblez pour l'entendre dans la vidéo.",
    )


def test_a_video_without_the_record_only_gets_a_hint_from_the_dates(tmp_path: Path) -> None:
    settings, run_dir = _assembled_run(tmp_path)
    state = RunState.load(run_dir)
    state.assembled = None
    state.save(run_dir)
    made = (run_dir / rs.FINAL).stat().st_mtime
    for index in range(7):
        os.utime(_image(run_dir, index), (made - 10, made - 10))
    assert assembled.why_outdated(run_dir, settings) == ([], None)
    os.utime(_image(run_dir, 2), (made + 10, made + 10))
    assert assembled.why_outdated(run_dir, settings)[0] == [2]


@requires_ffmpeg
def test_an_update_of_the_engines_is_not_a_changed_picture(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings, run_dir = _assembled_run(tmp_path)
    monkeypatch.setattr("video_pipeline.engines.montage.preview_state.ENGINE_VERSION", 999)
    monkeypatch.setattr("video_pipeline.engines.montage.preview_state.DIAGRAM_VERSION", 999)
    assert assembled.why_outdated(run_dir, settings) == ([], None)


def _white_share(video: Path, second: float) -> float:
    command = [ffmpeg(), "-v", "error", "-ss", str(second), "-i", str(video), "-frames:v", "1"]
    raw = subprocess.run([*command, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    pixels = [raw[i : i + 3] for i in range(0, len(raw), 3)]
    return sum(min(p) > 235 for p in pixels) / len(pixels)


@requires_ffmpeg
def test_assembling_again_puts_the_new_picture_in_the_video(tmp_path: Path) -> None:
    settings, run_dir = _settings(), _run(tmp_path)
    (run_dir / rs.CLIPS_DIR / "scene_01.mp4").unlink()  # scene 2 is a still picture
    RunState(topic="t").save(run_dir)
    final = run_dir / rs.FINAL

    def assemble() -> float:
        assemble_from_segments(settings, run_dir, final)
        state = RunState.load(run_dir)
        assembled.record(run_dir, settings, state)
        state.save(run_dir)
        timeline = json.loads((run_dir / rs.TIMELINE).read_text(encoding="utf-8"))
        scene = timeline["scenes"][1]
        return _white_share(final, scene["start"] + scene["duration"] * 0.75)

    before = assemble()
    make_color_image(run_dir / "visuals" / "scene_01.png", "white", "216x384")
    assert assembled.why_outdated(run_dir, settings)[0] == [1]
    assert assemble() > before + 0.1
    assert assembled.why_outdated(run_dir, settings) == ([], None)
