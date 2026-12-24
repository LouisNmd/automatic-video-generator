"""The hook clip moves in its first second, and the opening has no fade-in (#110). Real ffmpeg, no network."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.clips.clip_motion import hook_motion_warning, motion_score
from video_pipeline.engines.montage.effects import build_effects

from .conftest import requires_ffmpeg


def _clip(path: Path, speed: float) -> Path:
    """A 2 s clip: a red square crossing a blue picture at ``speed`` pixels per second (0 = a still picture)."""
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=2:r=24",
            "-f", "lavfi", "-i", "color=c=red:s=80x80:d=2:r=24",
            "-filter_complex", f"[0][1]overlay=x='t*{speed}':y=50",
            "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


@requires_ffmpeg
def test_a_still_clip_is_warned_about(tmp_path: Path) -> None:
    clip = _clip(tmp_path / "fixe.mp4", 0)
    assert motion_score(clip) == pytest.approx(0.0, abs=0.01)
    warning = hook_motion_warning(clip, Settings().clips.hook_min_motion)
    assert warning is not None and "première seconde" in warning and "scène 1" in warning


@requires_ffmpeg
def test_a_clip_that_moves_is_not_warned_about(tmp_path: Path) -> None:
    clip = _clip(tmp_path / "bouge.mp4", 90)
    assert (motion_score(clip) or 0) > Settings().clips.hook_min_motion
    assert hook_motion_warning(clip, Settings().clips.hook_min_motion) is None


@requires_ffmpeg
def test_only_the_first_second_counts(tmp_path: Path) -> None:
    """A clip that is still then moves is judged on its start: here the square only starts at 1.5 s."""
    clip = tmp_path / "tard.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=3:r=24",
            "-f", "lavfi", "-i", "color=c=red:s=80x80:d=3:r=24",
            "-filter_complex", "[0][1]overlay=x='max(0,t-1.5)*200':y=50",
            "-pix_fmt", "yuv420p", str(clip),
        ],
        check=True,
    )  # fmt: skip
    assert hook_motion_warning(clip, 0.1) is not None


def test_an_unreadable_clip_gives_no_warning(tmp_path: Path) -> None:
    broken = tmp_path / "casse.mp4"
    broken.write_bytes(b"not a video")
    assert hook_motion_warning(broken, 0.1) is None
    assert hook_motion_warning(tmp_path / "absent.mp4", 0.1) is None


def _timeline() -> Timeline:
    scenes = []
    for i in range(3):
        words = [WordTiming(text="mot", start=i * 2.0, end=i * 2.0 + 0.5)]
        scenes.append(SceneTiming(index=i, text="mot", audio_path="x", start=i * 2.0, duration=2.0, words=words))
    return Timeline(voice_engine="t", scenes=scenes)


def test_the_first_scene_never_gets_a_flash_fade_in() -> None:
    effects = build_effects(Settings(), _timeline(), [], AssemblyOptions(flash_scenes=[0, 1]))
    assert [e.flash for e in effects.scenes] == [False, True, False]
    assert any("scène 1" in w and "flash" in w for w in effects.warnings)


def test_the_assembler_has_no_video_fade_on_the_opening() -> None:
    """The only video fade of the assembler is the white flash (and it is off on scene 0); nothing else fades in."""
    folder = Path("src/video_pipeline/engines/montage")
    source = "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*.py")))
    video_fades = [line for line in source.splitlines() if "fade=" in line and "afade" not in line]
    assert len(video_fades) == 1 and "color=white" in video_fades[0]


def test_the_hook_setting_and_the_prompt() -> None:
    assert Settings().clips.hook_min_motion > 0
    prompt = Path("prompts/script_system.txt").read_text(encoding="utf-8")
    # The image of scene 1 is written by first_image_system.txt (#467): the script prompt only asks it to move.
    assert "TOUT DE SUITE" in prompt and "visage d'un personnage de `cast`" not in prompt


def test_the_run_detail_warns_about_a_still_hook_clip(tmp_path: Path) -> None:
    from video_pipeline.app.run_detail import build_detail

    from .test_run_page import full_run

    run = full_run(tmp_path / "output")
    (run / "clips").mkdir(exist_ok=True)
    _clip(run / "clips" / "scene_00.mp4", 0)
    detail = build_detail(run, Settings())
    assert detail.scenes[0].clip.warning and "première seconde" in detail.scenes[0].clip.warning
    assert detail.scenes[1].clip.warning is None
    moving = Settings()
    moving.clips.hook_min_motion = 0
    assert build_detail(run, moving).scenes[0].clip.warning is None, "0 switches the warning off"
