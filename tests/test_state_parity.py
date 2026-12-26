"""The app and ``video-gen status`` read the stages from the same source (#313)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import SECRET_FIELDS, Settings, app_support_dir, load_app_settings, load_settings
from video_pipeline.engines.voice.voice_generator import TAKE_DATA, VoiceGenerator, compose_take
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.validation import stage_states

from .conftest import requires_ffmpeg
from .test_pipeline import SCRIPT
from .test_validation import _validate_in_order, pipe  # noqa: F401  (fixture)


def _with_take(pipeline: Pipeline) -> Path:
    run_dir = pipeline.generate_assets("sujet", until="voice")
    generator = VoiceGenerator(pipeline.settings)
    key = generator._take_key(compose_take([s["text"] for s in SCRIPT["scenes"]], generator.direction))
    (run_dir / rs.VOICE_DIR / TAKE_DATA).write_text(json.dumps({"key": key}), encoding="utf-8")
    _validate_in_order(pipeline.settings, run_dir, ["script", "factcheck", "voice"])
    return run_dir


def test_the_state_view_has_no_secret_nor_environment_switch() -> None:
    settings = Settings()
    for name in SECRET_FIELDS:
        setattr(settings, name, "secret")
    settings.use_elevenlabs = False
    view = settings.state_view()
    assert all(getattr(view, name) == "" for name in SECRET_FIELDS)
    assert view.use_elevenlabs is True
    assert view.voice == settings.voice


@requires_ffmpeg
def test_the_states_are_the_same_with_and_without_the_keys(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = _with_take(pipeline)
    with_key = pipeline.settings.model_copy(deep=True)
    with_key.use_elevenlabs, with_key.elevenlabs_api_key = True, "k"
    without = pipeline.settings.model_copy(deep=True)
    without.use_elevenlabs, without.elevenlabs_api_key, without.gemini_api_key = False, "", ""
    for settings in (with_key, without):
        settings.voice.stability = 0.9  # a setting that changes the take: both readers must see it
    before = {p.name: p.stat().st_mtime_ns for p in run_dir.iterdir()}
    states = stage_states(run_dir, with_key)
    assert states == stage_states(run_dir, without)
    assert next(s for s in states if s.stage == "voice").status == "stale"
    assert before == {p.name: p.stat().st_mtime_ns for p in run_dir.iterdir()}, "reading writes nothing"


def test_the_cli_gives_priority_to_the_settings_of_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIDEO_GEN_APP", raising=False)
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("voice:\n  speed: 1.0\n", encoding="utf-8")
    assert load_settings().from_app == ()

    stored = app_support_dir() / "settings.json"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_text(json.dumps({"voice": {"speed": 1.2}}), encoding="utf-8")
    settings = load_settings()
    assert settings.voice.speed == 1.2
    assert settings.from_app == ("voix",)
    assert settings.voice == load_app_settings(stored).voice


@requires_ffmpeg
def test_status_shows_the_stages_of_the_app(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = _with_take(pipeline)
    pipeline.settings._from_app = ("voix",)
    text = pipeline.status(run_dir)
    assert "Étapes (comme dans l'application) :" in text
    assert "Voix" in text and "validée le " in text and "verrouillée" in text
    assert "Dossier de données : " in text
    assert "Réglage pris dans settings.json : voix" in text
