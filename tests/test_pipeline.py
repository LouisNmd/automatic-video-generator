from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.pipeline import Pipeline
from video_pipeline.script_models import visual_plan
from video_pipeline.timeline import WordTiming
from video_pipeline.visuals import Candidate, ScoredCandidate, VisualsFetcher
from video_pipeline.voice_generator import VoiceGenerator

from .conftest import make_color_image, make_tone, requires_ffmpeg

SCRIPT = {
    "title": "Test",
    "hook": "Hook",
    "scenes": [
        {"text": "Première scène courte.", "visual_query": "crown"},
        {"text": "Deuxième scène.", "visual_query": "castle"},
        {"text": "Troisième et dernière.", "visual_query": "letter"},
    ],
}


class FakeScriptGen:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, topic: str, output_path: Path) -> dict[str, Any]:
        self.calls += 1
        output_path.write_text(json.dumps(SCRIPT), encoding="utf-8")
        return json.loads(json.dumps(SCRIPT))


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Pipeline, dict[str, list[Any]]]:
    calls: dict[str, list[Any]] = {"tts": [], "visuals": []}

    def fake_tts(self: VoiceGenerator, text: str, path: Path) -> list[WordTiming]:
        calls["tts"].append(text)
        make_tone(path, 0.6)
        return [WordTiming(text=w, start=i * 0.1, end=i * 0.1 + 0.09) for i, w in enumerate(text.split())]

    counter = iter(range(1000))

    def fake_find(
        self: VisualsFetcher, scenes: list[dict[str, Any]], index: int, out: Path, exclude: set[str]
    ) -> list[ScoredCandidate]:
        calls["visuals"].append((index, visual_plan(scenes[index]).description, set(exclude)))
        photo_id = str(next(counter))
        return [ScoredCandidate(candidate=Candidate(source="fake", source_id=photo_id, download_url=photo_id))]

    def fake_fetch(url: str, target: Path) -> Path:
        return make_color_image(target.with_suffix(".jpg"), "red")

    monkeypatch.setattr(VisualsFetcher, "_find_candidates", fake_find)
    monkeypatch.setattr("video_pipeline.visuals.fetch_image", fake_fetch)
    monkeypatch.setattr(VoiceGenerator, "_edge_tts", fake_tts)
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.visuals.judge = False
    settings.visuals.ai.enabled = False
    settings.output_dir = tmp_path / "output"
    settings.assembler.ken_burns = False
    settings.assembler.music_path = str(tmp_path / "no-music.mp3")
    pipe = Pipeline(settings)
    pipe._script_gen = FakeScriptGen()  # type: ignore[assignment]
    return pipe, calls


@requires_ffmpeg
def test_generate_then_edit_only_redoes_changed_scenes(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("Le roi et le sandwich")
    assert len(calls["tts"]) == 3 and len(calls["visuals"]) == 3
    state = rs.RunState.load(run_dir)
    assert all(state.steps[s].status == "done" for s in ("script", "voice", "visuals", "captions"))

    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][1]["text"] = "Deuxième scène, corrigée à la main."
    script["scenes"][2]["visual_query"] = "old letter"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")

    pipe.resume(run_dir)
    assert calls["tts"][3:] == ["Deuxième scène, corrigée à la main."]
    assert [c[0] for c in calls["visuals"][3:]] == [2]
    assert pipe._script_gen.calls == 1  # type: ignore[union-attr]


@requires_ffmpeg
def test_regenerate_one_visual_excludes_the_previous_photo(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("sujet")
    pipe.resume(run_dir, force={"visuals": {0}})
    index, _, exclude = calls["visuals"][-1]
    # The previous photo of scene 0 and the photos of the other scenes are excluded.
    assert index == 0 and exclude == {"fake:0", "fake:1", "fake:2"}


@requires_ffmpeg
def test_image_replaced_by_hand_is_kept(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, calls = pipeline
    run_dir = pipe.generate_assets("sujet")
    (run_dir / "visuals" / "scene_01.jpg").unlink()
    make_color_image(run_dir / "visuals" / "scene_01.png", "blue")
    pipe.resume(run_dir)
    assert len(calls["visuals"]) == 3
    assert (run_dir / "visuals" / "scene_01.png").exists()


@requires_ffmpeg
def test_failed_step_is_recorded_and_resume_continues(
    pipeline: tuple[Pipeline, dict[str, list[Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    pipe, calls = pipeline
    original = VisualsFetcher._find_candidates

    def flaky(
        self: VisualsFetcher, scenes: list[dict[str, Any]], index: int, out: Path, exclude: set[str]
    ) -> list[ScoredCandidate]:
        if index == 2:
            raise LookupError("no photo")
        return original(self, scenes, index, out, exclude)

    monkeypatch.setattr(VisualsFetcher, "_find_candidates", flaky)
    with pytest.raises(RuntimeError, match="scène 2"):
        pipe.generate_assets("sujet")
    run_dir = next((pipe.settings.output_dir).iterdir())
    assert rs.RunState.load(run_dir).steps["visuals"].status == "failed"

    monkeypatch.setattr(VisualsFetcher, "_find_candidates", original)
    pipe.resume(run_dir)
    assert len(calls["tts"]) == 3, "voice must not be generated twice"
    assert [c[0] for c in calls["visuals"]] == [0, 1, 2]


@requires_ffmpeg
def test_assemble_writes_the_final_video(pipeline: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipe, _ = pipeline
    run_dir = pipe.generate_assets("sujet")
    output = pipe.assemble(run_dir)
    assert output.exists()
    assert rs.RunState.load(run_dir).steps["assemble"].status == "done"
    assert "assemble  done" in pipe.status(run_dir)
