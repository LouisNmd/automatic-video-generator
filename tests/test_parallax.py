"""What the two local models find in a drawing (#422): silhouette, depth, cache, and the keys of a flame (#474)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest

from tests.conftest import requires_ffmpeg
from tests.test_motion2d_render import drawn, run  # noqa: F401
from video_pipeline.core import local_models as model
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.engines.montage.inputs import load_inputs
from video_pipeline.engines.motion2d import parallax
from video_pipeline.engines.motion2d.render import scene_setup, segment_key_2d


def depth_map() -> parallax.Floats:
    """A far wall on top, a floor coming nearer downwards."""
    return np.asarray(np.repeat(np.linspace(0, 1, 240, dtype=np.float32)[:, None] ** 2, 135, axis=1), np.float32)


@pytest.fixture
def fake_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Two « models » that are there and answer drawn maps; lists the calls."""
    fakes = (model.Model("a.onnx", "", "", 4), model.Model("b.onnx", "", "", 4))
    monkeypatch.setattr(model, "MODELS", fakes)
    model.models_dir().mkdir(parents=True, exist_ok=True)
    for fake in fakes:
        model.model_path(fake).write_bytes(b"fake")
    calls: list[str] = []

    def depth(_: object) -> parallax.Floats:
        calls.append("depth")
        return np.asarray(cv2.resize(depth_map(), (256, 256)), np.float32)

    def figures(_: object) -> parallax.Floats:
        calls.append("figures")
        sure = np.zeros((1024, 1024), np.float32)
        sure[300:900, 400:600] = 1
        return sure

    monkeypatch.setattr(parallax, "_predict_depth", depth)
    monkeypatch.setattr(parallax, "_predict_figures", figures)
    yield calls


def test_the_silhouette_reaches_what_touches_it_and_keeps_the_gap_under_an_arm() -> None:
    sure = np.zeros((1024, 1024), np.float32)
    sure[200:600, 300:500] = 0.99
    sure[600:700, 380:400] = 0.2  # a foot the model is not sure of
    sure[100:160, 800:860] = 0.2  # not touching anything sure
    sure[300:360, 320:360] = 0.0  # a pinhole
    mask = parallax._silhouette(sure, (1080, 1920))
    assert mask[1250, 410] == 1 and mask[240, 880] == 0 and mask[620, 357] == 1


def test_a_drawing_is_measured_once(fake_models: list[str], tmp_path: Path) -> None:
    source = np.zeros((960, 540, 3), np.uint8)
    first = parallax.measure(source, tmp_path / "depth")
    again = parallax.measure(source, tmp_path / "depth")
    assert np.array_equal(first.mask, again.mask) and np.array_equal(first.fill, again.fill)
    assert sorted(fake_models) == ["depth", "figures"]
    parallax.measure(source + 1, tmp_path / "depth")
    assert len(fake_models) == 4


def test_a_damaged_model_is_never_loaded(fake_models: list[str]) -> None:
    with pytest.raises(ValueError, match="abîmé"):
        model.checked_path(model.MODELS[0])


@requires_ffmpeg
def test_the_depth_only_enters_the_key_of_a_scene_lit_by_a_flame(
    drawn: tuple[Settings, Path],  # noqa: F811
    fake_models: list[str],
) -> None:
    settings, run_dir = drawn

    def key() -> tuple[bool, str]:
        setup = scene_setup(settings, run_dir, 2, load_inputs(settings, run_dir))
        return setup.compute_depth, segment_key_2d(setup)

    lit, with_models = key()
    last = model.model_path(model.MODELS[1])
    last.unlink()
    unlit, without_models = key()
    assert lit and not unlit and with_models != without_models
    last.write_bytes(b"fake")
    choices = run_dir / rs.VISUALS_DIR / "layers" / "choices.json"
    choices.write_text(json.dumps({"scenes": {"2": {"effects": []}}}), encoding="utf-8")
    assert not key()[0]  # no flame on this scene: nothing reads the depth
    assert not fake_models  # a key never measures a drawing
