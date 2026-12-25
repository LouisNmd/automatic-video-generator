"""« Décor vivant avec personnage » (#290): the place of one picture lives, the protected characters do not."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.layers.checks import check_layer
from video_pipeline.engines.images.layers.generator import LayerGenerator
from video_pipeline.engines.motion2d import recipes as R
from video_pipeline.engines.motion2d.dust import Dust

from .test_layers import make_script

#: A decor description that switches on water, leaves, birds, snow and dust.
TEXT = "a snowy harbour: the sea, green trees, a cloudy sky with gulls, dust in a sunbeam"
#: The blue coat of the character, as ``(x, y, radius)``: x over the width, y and radius over the height.
ZONE = (0.5, 0.72, 0.13)


def picture() -> np.ndarray[Any, Any]:
    """Sky, sea, foliage and a character dressed in the colour of the sea (the trap of the ticket)."""
    img = np.zeros((1920, 1080, 3), np.uint8)
    img[:800] = (235, 205, 160)  # sky
    img[800:] = (150, 110, 40)  # sea
    cv2.line(img, (0, 800), (1080, 800), (20, 20, 20), 14)  # the inked horizon
    for y in range(830, 1920, 37):
        cv2.line(img, (0, y), (1080, y), (175, 135, 60), 6)
    cv2.circle(img, (150, 760), 170, (60, 150, 60), -1)  # a tree
    for x in range(40, 280, 30):
        cv2.line(img, (x, 650), (x + 20, 880), (40, 110, 40), 5)
    cv2.ellipse(img, (540, 1380), (110, 230), 0, 0, 360, (165, 120, 45), -1)  # the coat
    for y in range(1200, 1580, 24):
        cv2.line(img, (450, y), (630, y), (190, 150, 70), 5)
    cv2.circle(img, (540, 1110), 70, (150, 180, 230), -1)
    return img


def scene_inputs(protect: list[tuple[float, float, float]]) -> R.SceneInputs:
    return R.SceneInputs(
        recipe="living_scene",
        frames=60,
        fps=30,
        images={"scene": picture()},
        decor_text=TEXT,
        protect=protect,
    )


def _disc(zone: tuple[float, float, float]) -> np.ndarray[Any, Any]:
    keep = R._protection((1920, 1080, 3), [zone])
    assert keep is not None
    return np.asarray(keep == 255)


def test_nothing_changes_inside_a_protected_zone_while_the_rest_moves(monkeypatch: pytest.MonkeyPatch) -> None:
    # Since #478 the dust is in the air, in front of the characters: it is left out here (test_motion2d_dust.py).
    monkeypatch.setattr(Dust, "apply", lambda *_: None)
    frame = R.renderer(scene_inputs([ZONE]))
    base = R.decor_canvas(picture())
    inside = _disc(ZONE)
    assert inside.sum() > 100_000
    for i in (0, 7, 31, 59):
        shown = frame(i)
        assert np.array_equal(shown[inside], base[inside]), f"frame {i}"
        assert np.any(shown[~inside] != base[~inside])


def test_without_a_zone_water_leaves_and_birds_stay_still(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[R.Decor] = []
    real = R.Decor

    def spy(*args: Any, **kwargs: Any) -> R.Decor:
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(R, "Decor", spy)
    R.renderer(scene_inputs([]))
    calm = made[-1]
    assert calm.water is None and calm.foliage is None and calm.birds is None and calm.smoke is None
    assert calm.snow and calm.moves, "snow moves no shape: it stays"
    R.renderer(scene_inputs([ZONE]))
    assert made[-1].water is not None and made[-1].foliage is not None


def test_a_picture_with_nothing_to_move_is_listed_to_check() -> None:
    flat = np.asarray(np.random.default_rng(1).integers(0, 90, (1920, 1080)), dtype=np.uint8)
    flat = np.dstack([flat] * 3)  # grey grain: no sky, no water, no leaf, no light
    assert [r.code for r in check_layer("scene", flat)] == ["immobile"]
    assert check_layer("scene", picture()) == []


def test_one_drawing_per_scene_with_the_characters_references(tmp_path: Path) -> None:
    raw = make_script()
    raw["scenes"].insert(5, dict(raw["scenes"][3]))  # the same group scene again, after an object
    specs, used, _ = LayerGenerator(Settings()).specs(raw, None, tmp_path)
    first, again = (next(s for s in specs if s.id == f"scene:{i}") for i in (3, 5))
    assert first.cast == again.cast == ["elizabeth"] and "elements that could move" in first.prompt
    assert Script.model_validate(raw).scenes[3].staging is not None and used == list(range(8))
