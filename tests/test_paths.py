"""Resources (shipped with the code) and data (the user's working folder) are resolved apart."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from video_pipeline.core import config
from video_pipeline.core.config import (
    data_path,
    data_root,
    find_project_root,
    load_app_settings,
    load_settings,
    resource_path,
    resource_root,
    settings_to_json,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VIDEO_GEN_DATA", "VIDEO_GEN_ROOT", "VIDEO_GEN_APP", "VIDEO_GEN_SETTINGS_JSON", "OUTPUT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "_LOADED_FROM_FILE", {})


def test_from_the_repository_both_roots_are_the_repository() -> None:
    repo = find_project_root()
    assert (repo / "config" / "settings.yaml").exists()
    assert resource_root() == repo == data_root()
    assert resource_path("prompts/script_system.txt").exists()
    assert data_path("output") == repo / "output"
    assert data_path("/abs/elsewhere") == Path("/abs/elsewhere")


def test_cli_without_new_variable_keeps_the_same_paths() -> None:
    settings = load_settings()
    repo = find_project_root()
    assert settings.output_dir == repo / "output"
    assert settings.temp_dir == repo / "temp"


def test_data_folder_moves_runs_but_not_resources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    assert data_root() == tmp_path
    assert resource_root() == find_project_root()
    settings = load_settings()
    assert settings.output_dir == tmp_path / "output"
    assert settings.temp_dir == tmp_path / "temp"


def test_video_gen_root_is_still_honoured_for_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_ROOT", str(tmp_path))
    assert data_root() == tmp_path
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    assert data_root() == tmp_path / "data"


def test_frozen_app_reads_resources_from_the_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert resource_root() == tmp_path / "bundle"
    assert config.app_mode()
    assert data_root() == Path.home() / "Documents" / "Video Generator"
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "work"))
    assert data_root() == tmp_path / "work"


def test_data_settings_yaml_wins_over_the_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    assert load_settings().project.max_hook_words == 12  # default file of the repository
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("project:\n  max_hook_words: 7\n", encoding="utf-8")
    assert load_settings().project.max_hook_words == 7


def test_settings_are_read_again_on_every_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=first\n", encoding="utf-8")
    assert load_settings().gemini_api_key == "first"
    env.write_text("GEMINI_API_KEY=second\n", encoding="utf-8")
    assert load_settings().gemini_api_key == "second"
    env.write_text("", encoding="utf-8")
    assert load_settings().gemini_api_key == ""
    monkeypatch.setenv("GEMINI_API_KEY", "terminal")
    env.write_text("GEMINI_API_KEY=file\n", encoding="utf-8")
    assert load_settings().gemini_api_key == "terminal", "a value exported in the terminal still wins"


def test_app_mode_ignores_env_and_settings_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    monkeypatch.setenv("VIDEO_GEN_APP", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / ".env").write_text("GEMINI_API_KEY=from_env_file\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("project:\n  max_hook_words: 3\n", encoding="utf-8")
    settings_json = tmp_path / "settings.json"
    settings_json.write_text(json.dumps({"project": {"max_hook_words": 9}}), encoding="utf-8")

    settings = load_settings(settings_json=settings_json)
    assert settings.project.max_hook_words == 9
    assert settings.gemini_api_key == ""
    assert config.ENV_FILE is None
    assert "Réglages › Clés API" in config.missing_setting("GEMINI_API_KEY")
    assert load_settings().project.max_hook_words == 12, "app mode without a file: defaults, never the yaml"

    monkeypatch.setenv("GEMINI_API_KEY", "from_process_env")
    assert load_settings(settings_json=settings_json).gemini_api_key == "from_process_env"


def test_secrets_never_come_from_or_go_to_the_settings_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"anthropic_api_key": "sk-leaked", "voice": {"speed": 1.1}}), encoding="utf-8")
    settings = load_app_settings(path)
    assert settings.anthropic_api_key == ""
    assert settings.voice.speed == 1.1
    settings.anthropic_api_key = "sk-secret"
    stored = settings_to_json(settings)
    assert "anthropic_api_key" not in stored and "sk-secret" not in json.dumps(stored)


def test_invalid_settings_file_is_reported_in_french(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="Réglages illisibles"):
        load_app_settings(path)
