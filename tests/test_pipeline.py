from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.images.visuals.ai_image import GeminiImageGenerator
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow.pipeline import Pipeline

from .conftest import make_color_image, make_tone, pixel_at, requires_ffmpeg


def _scene(text: str, beat: str, action: str) -> dict[str, Any]:
    return {
        "text": text,
        "beat": beat,
        "shot": {"action": action, "characters": ["roi"], "camera": "static", "light": "firelight"},
        "claims": [],
    }


def _scene(text: str, beat: str, action: str) -> dict[str, Any]:
    return {
        "text": text,
        "beat": beat,
        "shot": {"action": action, "characters": ["roi"], "camera": "static", "light": "firelight"},
        "claims": [],
    }


SCRIPT = {
    "title": "Test 👑",
    "hook": "Hook",
    "setting": "France, 1700",
    "palette": "warm",
    "cast": [{"id": "roi", "name": "le roi", "real_person": False, "look": "old king, red cloak"}],
    "scenes": [
        _scene("Première scène courte.", "hook", "the king eats a sandwich"),
        _scene("Deuxième scène.", "stakes", "the king frowns"),
        _scene("Troisième et dernière.", "payoff", "the king laughs"),
    ],
    "description": "d",
    "hashtags": ["h"],
}


class FakeScriptGen:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, topic: str, output_path: Path, brief: str = "") -> dict[str, Any]:
        self.calls += 1
        output_path.write_text(json.dumps(SCRIPT), encoding="utf-8")
        return json.loads(json.dumps(SCRIPT))


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Pipeline, dict[str, list[Any]]]:
    calls: dict[str, list[Any]] = {"tts": [], "images": []}
    failing: set[str] = set()
    calls["failing"] = failing  # type: ignore[assignment]

    def fake_tts(self: VoiceGenerator, text: str, path: Path) -> list[WordTiming]:
        calls["tts"].append(text)
        make_tone(path, 0.6)
        return [WordTiming(text=w, start=i * 0.1, end=i * 0.1 + 0.09) for i, w in enumerate(text.split())]

    def fake_image(self: GeminiImageGenerator, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        name = target.name.replace(".new.png", "")
        if name in failing:
            raise ValueError("refusé")
        calls["images"].append(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        return make_color_image(target, ["red", "green", "blue", "white"][len(calls["images"]) % 4], "360x640")

    monkeypatch.setattr(VoiceGenerator, "_edge_tts", fake_tts)
    monkeypatch.setattr(GeminiImageGenerator, "generate", fake_image)
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.gemini_api_key = "k"
    settings.clips.enabled = False
    settings.output_dir = tmp_path / "output"
    settings.assembler.ken_burns = False
    settings.assembler.music_path = str(tmp_path / "no-music.mp3")
    pipe = Pipeline(settings)
    pipe._script_gen = FakeScriptGen()  # type: ignore[assignment]
    return pipe, calls


@pytest.mark.slow
@requires_ffmpeg
def test_generate_then_edit_only_redoes_changed_scenes(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("Le roi et le sandwich")
    assert len(calls["tts"]) == 3
    assert sorted(calls["images"]) == ["roi", "scene_00", "scene_01", "scene_02"]
    state = rs.RunState.load(run_dir)
    assert all(state.steps[s].status == "done" for s in ("script", "voice", "visuals", "captions"))
    assert state.steps["visuals"].detail == "3 images clés"

    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][1]["text"] = "Deuxième scène, corrigée à la main."
    script["scenes"][2]["shot"]["action"] = "the king cries"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")

    pipe.resume(run_dir)
    assert calls["tts"][3:] == ["Deuxième scène, corrigée à la main."]
    assert calls["images"][4:] == ["scene_02"]
    assert pipe._script_gen.calls == 1  # type: ignore[union-attr]


@pytest.mark.slow
@requires_ffmpeg
def test_regenerate_one_key_frame(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("sujet")
    pipe.resume(run_dir, force={"visuals": {0}})
    assert calls["images"][4:] == ["scene_00"]


@pytest.mark.slow
@requires_ffmpeg
def test_image_replaced_by_hand_is_kept(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("sujet")
    (run_dir / "visuals" / "scene_01.png").unlink()
    make_color_image(run_dir / "visuals" / "scene_01.jpg", "blue", "360x640")
    pipe.resume(run_dir)
    assert len(calls["images"]) == 4
    assert (run_dir / "visuals" / "scene_01.jpg").exists()


@pytest.mark.slow
@requires_ffmpeg
def test_failed_step_is_recorded_and_resume_continues(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    calls["failing"].add("scene_02")  # type: ignore[attr-defined]
    with pytest.raises(RuntimeError, match="scène 3"):
        pipe.generate_assets("sujet")
    run_dir = next((pipe.settings.output_dir).iterdir())
    assert rs.RunState.load(run_dir).steps["visuals"].status == "failed"

    calls["failing"].clear()  # type: ignore[attr-defined]
    pipe.resume(run_dir)
    assert len(calls["tts"]) == 3, "voice must not be generated twice"
    assert calls["images"][3:] == ["scene_02"]


@pytest.mark.slow
@requires_ffmpeg
def test_assemble_writes_the_final_video(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, _ = pipeline
    run_dir = pipe.generate_assets("sujet")
    output = pipe.assemble(run_dir)
    assert output.exists()
    assert rs.RunState.load(run_dir).steps["assemble"].status == "done"
    assert "assemble  done" in pipe.status(run_dir)


@pytest.mark.slow
@requires_ffmpeg
def test_clips_are_made_on_animate_and_reused_by_assemble(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    from .test_clips import FakeClips

    pipe, _ = pipeline
    pipe.settings.clips.enabled = True
    pipe.settings.wavespeed_api_key = "sk"
    maker = FakeClips(pipe.settings)
    pipe.clips.client = maker
    run_dir = pipe.generate_assets("sujet")
    assert maker.created == [], "clips are paid: never made before the human check"

    # One scene to try the model: only that clip is paid, even though the others have none yet.
    pipe.resume(run_dir, force={"clips": {1}})
    assert maker.scenes() == ["scene_01"]
    assert rs.RunState.load(run_dir).steps["clips"].detail == "1/3 clips"

    pipe.animate(run_dir)
    assert maker.scenes(1) == ["scene_00", "scene_02"]
    assert rs.RunState.load(run_dir).steps["clips"].detail == "3/3 clips"

    pipe.resume(run_dir, force={"clips": {1}})
    assert maker.scenes(3) == ["scene_01"]

    output = pipe.assemble(run_dir)
    assert len(maker.created) == 4
    r, g, b = pixel_at(output, 0.3, y=960)
    assert g > 100 and r < 60 and b < 60, "the green clip is shown, not the key frame"


@pytest.mark.slow
@requires_ffmpeg
def test_animate_can_pick_scenes_and_assemble_keeps_the_others_still(
    pipeline: tuple[Pipeline, dict[str, list[Any]]],
) -> None:
    from video_pipeline.engines.clips.generator import ClipGenerator

    from .test_clips import FakeClips

    pipe, _ = pipeline
    pipe.settings.clips.enabled = True
    pipe.settings.wavespeed_api_key = "sk"
    maker = FakeClips(pipe.settings)
    pipe.clips.client = maker
    run_dir = pipe.generate_assets("sujet")

    pipe.animate(run_dir, scenes={1})
    assert maker.scenes() == ["scene_01"]
    assert ClipGenerator.selection(run_dir / rs.CLIPS_DIR) == [1]

    pipe.assemble(run_dir)
    assert len(maker.created) == 1, "assemble does not pay for the scenes left as stills"

    pipe.animate(run_dir, select_all=True)
    assert ClipGenerator.selection(run_dir / rs.CLIPS_DIR) is None
    assert maker.scenes(1) == ["scene_00", "scene_02"]
