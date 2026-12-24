from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.core import config
from video_pipeline.core.config import Settings, find_env_file, find_project_root, load_env_file, missing_setting
from video_pipeline.workflow.check import report


def test_env_file_is_found_in_the_data_folder_then_the_project_then_the_current_folder(tmp_path: Path) -> None:
    root, cwd, data = tmp_path / "root", tmp_path / "work" / "sub", tmp_path / "data"
    root.mkdir()
    data.mkdir()
    cwd.mkdir(parents=True)
    assert find_env_file(root, cwd, data) is None
    (tmp_path / "work" / ".env").write_text("A=1\n")
    assert find_env_file(root, cwd, data) == tmp_path / "work" / ".env"
    (root / ".env").write_text("A=2\n")
    assert find_env_file(root, cwd, data) == root / ".env"
    (data / ".env").write_text("A=3\n")
    assert find_env_file(root, cwd, data) == data / ".env"


def test_an_empty_exported_variable_does_not_hide_the_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_text('ELEVENLABS_API_KEY="sk_from_file"\nANTHROPIC_API_KEY=from_file\n')
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from_terminal")
    load_env_file(env)
    settings = Settings()
    assert settings.elevenlabs_api_key == "sk_from_file"
    assert settings.anthropic_api_key == "from_terminal"


def test_values_are_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ELEVENLABS_API_KEY", "  sk_abc \n")
    assert Settings().elevenlabs_api_key == "sk_abc"


def test_project_root_can_be_forced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_ROOT", str(tmp_path))
    assert find_project_root() == tmp_path


def test_missing_key_message_says_which_env_file_was_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(config, "ENV_FILE", None)
    assert "aucun fichier .env trouvé" in missing_setting("ELEVENLABS_API_KEY")
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    assert f"absente ou vide dans {tmp_path / '.env'}" in missing_setting("ELEVENLABS_API_KEY")


def test_check_flags_lookalike_files_typos_and_masks_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("{}")
    (tmp_path / ".env.txt").write_text("ELEVENLABS_API_KEY=x\n")
    env = tmp_path / ".env"
    env.write_text("ELEVEN_LABS_API_KEY=sk_1234567890\nANTHROPIC_API_KEY=sk-ant-abcdefghijkl\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    text = report(tmp_path, env, cwd=tmp_path)
    assert ".env.txt" in text and "renommez-le en .env" in text
    assert "'ELEVEN_LABS_API_KEY' (vouliez-vous dire ELEVENLABS_API_KEY ?)" in text
    assert "sk-a…ijkl" in text and "abcdefghijkl" not in text
    line = next(row for row in text.splitlines() if row.strip().startswith("ELEVENLABS_API_KEY "))
    assert "absente" in line


def test_missing_ffmpeg_is_reported_without_homebrew(monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline.core import tools
    from video_pipeline.workflow import check

    monkeypatch.setattr(tools, "find_tool", lambda name: None)
    monkeypatch.setattr(check, "missing_tools", tools.missing_tools)
    assert check.missing_tools() == ["ffmpeg", "ffprobe"]
    line = check.ffmpeg_report()[0]
    assert "INTROUVABLE" in line and "evermeet.cx" in line and "brew" not in line
