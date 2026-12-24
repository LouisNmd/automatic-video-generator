"""Settings files written with the options removed in #452 still load, and say what is ignored."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from loguru import logger

from video_pipeline.app import store
from video_pipeline.core import config

OLD = {
    "clips": {"provider": "sandai", "sandai": {"enhance_prompt": False}},
    "assembler": {"from_segments": False},
    "project": {"pacing": "varied"},
    "voice": {"beat_pauses": True},
}
NAMES = ("clips.provider", "assembler.from_segments", "project.pacing", "voice.beat_pauses")


@pytest.fixture
def warnings(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    monkeypatch.setattr(config, "_warned", set())
    seen: list[str] = []
    sink = logger.add(lambda message: seen.append(str(message)), level="WARNING", format="{message}")
    yield seen
    logger.remove(sink)


def test_the_app_settings_file_loads_and_warns_once(tmp_path: Path, warnings: list[str]) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(OLD), encoding="utf-8")
    for _ in range(2):
        config.load_app_settings(path)
    assert [sum(name in line for line in warnings) for name in NAMES] == [1, 1, 1, 1]


def test_a_yaml_file_loads_and_warns(tmp_path: Path, warnings: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path))
    monkeypatch.delenv("VIDEO_GEN_APP", raising=False)
    path = tmp_path / "old.yaml"
    path.write_text(yaml.safe_dump(OLD), encoding="utf-8")
    config.load_settings(path)
    assert all(any(name in line for line in warnings) for name in NAMES)


def test_the_old_defaults_stored_by_the_app_say_nothing(tmp_path: Path, warnings: list[str]) -> None:
    path = tmp_path / "settings.json"
    old_defaults = {
        "clips": {"provider": "wavespeed"},
        "assembler": {"from_segments": True},
        "project": {"pacing": "regular"},
        "voice": {"beat_pauses": False},
    }
    path.write_text(json.dumps(old_defaults), encoding="utf-8")
    config.load_app_settings(path)
    assert not warnings


def test_saving_again_drops_the_removed_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path))
    store.save_settings(dict(OLD))
    stored = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert "provider" not in stored["clips"] and "beat_pauses" not in stored["voice"]
