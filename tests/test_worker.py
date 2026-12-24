"""Progress events, machine mode (``video-gen worker``) and what the human check needs, as data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import events
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings, find_project_root
from video_pipeline.core.run_lock import run_lock
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.clips.generator import clip_length
from video_pipeline.engines.images.visuals.ai_image import GeminiImageGenerator
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.worker import run_worker
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.review import clips_estimate, validation_checklist

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_pipeline import SCRIPT


class FakeScriptGenerator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(self, topic: str, output_path: Path, brief: str = "") -> dict[str, Any]:
        output_path.write_text(json.dumps(SCRIPT), encoding="utf-8")
        return json.loads(json.dumps(SCRIPT))


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_tts(self: VoiceGenerator, text: str, path: Path) -> list[WordTiming]:
        make_tone(path, 0.6)
        return [WordTiming(text=w, start=i * 0.1, end=i * 0.1 + 0.09) for i, w in enumerate(text.split())]

    def fake_image(self: GeminiImageGenerator, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        return make_color_image(target, "red", "360x640")

    monkeypatch.setattr(VoiceGenerator, "_edge_tts", fake_tts)
    monkeypatch.setattr(GeminiImageGenerator, "generate", fake_image)
    monkeypatch.setattr("video_pipeline.workflow.pipeline.ScriptGenerator", FakeScriptGenerator)


@pytest.fixture
def app_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A working folder outside the repository, and the app's settings file."""
    data = tmp_path / "work"
    data.mkdir()
    monkeypatch.setenv("VIDEO_GEN_DATA", str(data))
    monkeypatch.setenv("VIDEO_GEN_APP", "1")  # restored after the test (the worker sets it too)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-value")
    monkeypatch.delenv("OUTPUT_DIR", raising=False)
    settings = {
        "use_elevenlabs": False,
        "factcheck": {"enabled": False},
        "clips": {"enabled": False},
        "assembler": {"ken_burns": False},
    }
    settings_json = tmp_path / "app-settings.json"
    settings_json.write_text(json.dumps(settings), encoding="utf-8")
    return data, settings_json


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if line.strip()]


@requires_ffmpeg
def test_worker_runs_a_whole_run_in_the_data_folder_and_writes_json_lines(
    fakes: None, app_data: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    data, settings_json = app_data
    repo_output = find_project_root() / "output"
    before = sorted(p.name for p in repo_output.iterdir())

    assert run_worker(["generate", "Le roi et le sandwich"], settings_json) == 0
    lines = _lines(capsys)
    final = lines[-1]
    assert final["type"] == "result" and final["ok"] and final["command"] == "generate"
    run_dir = Path(final["path"])
    assert run_dir.parent == data / "output"
    assert (run_dir / rs.SCRIPT).exists() and (run_dir / rs.VOICE).exists()
    assert (data / "logs" / "pipeline.log").exists()
    assert sorted(p.name for p in repo_output.iterdir()) == before, "nothing written in the repository"

    kinds = [line["type"] for line in lines]
    assert kinds[0] == "run" or "run" in kinds
    steps = [(line["step"], line["status"]) for line in lines if line["type"] == "step"]
    assert steps[:2] == [("script", "started"), ("script", "done")]
    for name in ("voice", "visuals", "captions"):
        assert (name, "started") in steps and (name, "done") in steps
    voice = [line for line in lines if line["type"] == "scene" and line["step"] == "voice"]
    assert [v["scene"] for v in voice if v["status"] == "done"] == [0, 1, 2]
    cast = [line for line in lines if line["type"] == "scene" and line.get("cast")]
    assert {c["scene"] for c in cast} == {"roi"}
    assert any(line["type"] == "log" for line in lines)
    assert "gemini-secret-value" not in json.dumps(lines)

    # status --json, from the same worker
    assert run_worker(["status", str(run_dir), "--json"], settings_json) == 0
    status = _lines(capsys)[-1]["data"]
    assert status["run"] == run_dir.name and status["topic"] == "Le roi et le sandwich"
    assert status["steps"]["voice"]["status"] == "done" and status["locked"] is False
    assert [item["id"] for item in status["checklist"]] == ["script", "voice", "visuals", "captions", "duration"]


def test_worker_ignores_env_and_yaml_in_app_mode(
    app_data: tuple[Path, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, settings_json = app_data
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    (data / ".env").write_text("ANTHROPIC_API_KEY=sk-from-env-file\n", encoding="utf-8")
    (data / "config").mkdir()
    (data / "config" / "settings.yaml").write_text("output_dir: elsewhere\n", encoding="utf-8")
    monkeypatch.setattr(
        "video_pipeline.app.cli.tools._suggest", lambda settings, args: {"key": settings.anthropic_api_key}
    )
    assert run_worker(["suggest"], settings_json) == 0
    assert _lines(capsys)[-1]["data"] == {"key": ""}


def test_worker_reports_errors_as_a_final_json_line(
    app_data: tuple[Path, Path], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _, settings_json = app_data
    assert run_worker(["status", str(tmp_path / "nope")], settings_json) == 1
    error = _lines(capsys)[-1]
    assert error == error | {"type": "error", "ok": False, "command": "status", "kind": "FileNotFoundError"}
    assert "ce dossier n'est pas un run" in error["message"]

    assert run_worker(["publish", str(tmp_path)], settings_json) == 1, "no upload command any more (#102)"
    assert _lines(capsys)[-1]["kind"] == "UsageError"

    assert run_worker(["bogus"], settings_json) == 1
    assert _lines(capsys)[-1]["kind"] == "UsageError"


def test_worker_refuses_a_locked_run(
    app_data: tuple[Path, Path], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _, settings_json = app_data
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    rs.RunState(topic="t").save(run_dir)
    with run_lock(run_dir, "animate"):
        # Another thread of the app, or another process: refused at once, nothing paid twice.
        import threading

        codes: list[int] = []
        thread = threading.Thread(target=lambda: codes.append(run_worker(["animate", str(run_dir)], settings_json)))
        thread.start()
        thread.join()
    assert codes == [1]
    assert _lines(capsys)[-1]["kind"] == "RunLockedError"


@pytest.mark.slow
@requires_ffmpeg
def test_events_reach_the_listener_and_nothing_happens_without_one(fakes: None, tmp_path: Path) -> None:
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.clips.enabled = False
    settings.gemini_api_key = "k"
    settings.output_dir = tmp_path / "output"
    received: list[events.Event] = []
    run_dir = Pipeline(settings, on_event=received.append).generate_assets("sujet")
    assert received[0]["type"] == "run" and received[0]["run"] == run_dir.name
    assert len([e for e in received if e["type"] == "run"]) == 1, "nested commands do not duplicate events"

    received.clear()
    Pipeline(settings, on_event=received.append).resume(run_dir, force={"visuals": {1}})
    visuals = [(e["scene"], e["status"]) for e in received if e["type"] == "scene" and e["step"] == "visuals"]
    assert ("roi", "reused") in visuals and (1, "started") in visuals and (1, "done") in visuals
    assert (0, "reused") in visuals

    count = len(received)
    Pipeline(settings).resume(run_dir)
    assert len(received) == count, "listener detached after the command"


@requires_ffmpeg
def test_clips_estimate_matches_the_cost_printed_by_the_cli(
    fakes: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.gemini_api_key = "k"
    settings.output_dir = tmp_path / "output"
    run_dir = Pipeline(settings).generate_assets("sujet")
    printed = capsys.readouterr().out

    estimate = clips_estimate(run_dir, settings)
    assert estimate is not None
    timeline = json.loads((run_dir / rs.TIMELINE).read_text(encoding="utf-8"))
    seconds = sum(clip_length(scene["duration"], settings) for scene in timeline["scenes"])
    assert estimate.scenes == 3 and estimate.seconds == seconds
    assert estimate.dollars == round(seconds * settings.clips.price_per_second, 2)
    assert f"{estimate.seconds} s, ~{estimate.dollars:.2f} $" in printed
    assert clips_estimate(run_dir, settings, scenes=[1]).scenes == 1  # type: ignore[union-attr]

    labels = [item.label for item in validation_checklist(run_dir, settings)]
    for n, label in enumerate(labels, 1):
        assert f"  {n}. {label}" in printed
    assert clips_estimate(tmp_path, settings) is None, "no voice yet: no estimate"
