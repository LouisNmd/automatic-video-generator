"""The facts of the removed montage that old fingerprints counted (#517): a change would stale assembled videos."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.workflow import legacy_edit


def test_the_old_camera_move_of_a_scene() -> None:
    settings = Settings()
    assert [legacy_edit.scene_move(settings, i, None) for i in range(5)] == ["in", "out", "left", "right", "in"]
    assert legacy_edit.scene_move(settings, 1, "left") == "left"
    assert legacy_edit.scene_move(settings, 1, "none") is None
    settings.assembler.ken_burns = False
    assert legacy_edit.scene_move(settings, 1, "left") is None


def test_the_old_depth_of_a_scene(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    monkeypatch.setattr(legacy_edit, "models_available", lambda: True)
    assert legacy_edit.scene_depth(settings, None, "in") == "soft"
    assert legacy_edit.scene_depth(settings, "strong", "in") == "strong"
    assert legacy_edit.scene_depth(settings, "flat", "in") is None
    assert legacy_edit.scene_depth(settings, "strong", None) is None
    monkeypatch.setattr(legacy_edit, "models_available", lambda: False)
    assert legacy_edit.scene_depth(settings, "strong", "in") is None


def test_only_a_video_joined_from_diagram_segments_was_assembled_with_it(tmp_path: Path) -> None:
    assert not legacy_edit.assembled_with_diagram(tmp_path)
    (tmp_path / "segments").mkdir()
    concat = tmp_path / "segments" / "concat.txt"
    concat.write_text("file 'scene_00.mp4'\n", encoding="utf-8")
    assert not legacy_edit.assembled_with_diagram(tmp_path)
    concat.write_text("file 'diagram_00.mp4'\n", encoding="utf-8")
    assert legacy_edit.assembled_with_diagram(tmp_path)
