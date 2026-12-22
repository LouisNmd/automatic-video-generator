"""A preview older than what the scene shows is not shown (#288). Dates are forced: no FFmpeg."""

from __future__ import annotations

import os
from pathlib import Path

from video_pipeline import run_state as rs
from video_pipeline.layers.models import LayerEntry, LayersIndex, SceneLayers
from video_pipeline.scene_render import preview_stale


def _file(path: Path, age: int, content: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.utime(path, (age, age))
    return path


def test_no_preview_is_never_stale(tmp_path: Path) -> None:
    _file(tmp_path / rs.VOICE, 2000)
    assert not preview_stale(tmp_path, 0)


def test_a_newer_image_clip_or_voice_makes_the_preview_stale(tmp_path: Path) -> None:
    for name, newer in (
        ("image", tmp_path / "a" / rs.VISUALS_DIR / "scene_00.png"),
        ("clip", tmp_path / "b" / rs.CLIPS_DIR / "scene_00.mp4"),
        ("voice", tmp_path / "c" / rs.VOICE),
    ):
        run = tmp_path / {"image": "a", "clip": "b", "voice": "c"}[name]
        _file(run / "segments" / "preview_00.mp4", 1000)
        _file(newer, 500)
        assert not preview_stale(run, 0), name
        _file(newer, 2000)
        assert preview_stale(run, 0), name


def test_only_the_drawings_of_the_scene_count(tmp_path: Path) -> None:
    layers = tmp_path / rs.VISUALS_DIR / "layers"
    index = LayersIndex(
        layers={
            "mine": LayerEntry(key="k", kind="decor", file="mine.png"),
            "other": LayerEntry(key="k", kind="decor", file="other.png"),
        },
        scenes={"0": SceneLayers(recipe="r", layers=["mine"]), "1": SceneLayers(recipe="r", layers=["other"])},
    )
    _file(layers / "index.json", 500, index.model_dump_json())
    _file(layers / "mine.png", 500)
    _file(layers / "other.png", 2000)
    _file(tmp_path / "segments" / "preview_00.mp4", 1000)
    assert not preview_stale(tmp_path, 0)
    _file(layers / "mine.png", 2000)
    assert preview_stale(tmp_path, 0)
