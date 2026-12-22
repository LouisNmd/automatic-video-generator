"""Ticking and combining the effects of a 2D scene, with one strength for all (#381)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.motion2d.recipes import STILL_NOTE, SceneInputs, renderer
from video_pipeline.scene2d_choices import Choices, SceneChoice, load_choices, save_choices
from video_pipeline.scene2d_effects import EFFECT_IDS, normalize, read_seen, write_seen

W, H = 1080, 1920


def room() -> np.ndarray:
    """A dark room drawn with ink lines: a floor and a chest."""
    out = np.full((H, W, 3), (48, 52, 60), np.uint8)
    cv2.rectangle(out, (0, 1450), (W, H), (40, 55, 80), -1)
    cv2.rectangle(out, (120, 1150), (520, 1450), (45, 70, 105), -1)
    cv2.rectangle(out, (120, 1150), (520, 1450), (15, 15, 20), 6)
    noise = np.random.default_rng(1).normal(0, 4, (H, W, 1))
    return np.clip(out + noise, 0, 255).astype(np.uint8)


def ray(image: np.ndarray) -> np.ndarray:
    """A shaft of light at 45 degrees."""
    a = math.radians(45)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    along = (xx - 616) * math.cos(a) - (yy - 776) * math.sin(a)
    across = (xx - 616) * math.sin(a) + (yy - 776) * math.cos(a)
    mask = np.clip((60 - np.abs(across)) / 18 + 0.5, 0, 1) * np.clip((500 - np.abs(along)) / 80, 0, 1)
    return np.clip(image + mask[..., None] * 70 * np.array([0.8, 0.95, 1.0]), 0, 255).astype(np.uint8)


def _inputs(**kw: Any) -> SceneInputs:
    base: dict[str, Any] = {
        "recipe": "living_set",
        "framing": "medium",
        "frames": 90,
        "fps": 30,
        "trigger": 1.0,
        "images": {"decor": ray(room())},
        "decor_text": "a quiet room",
    }
    return SceneInputs(**{**base, **kw})


def _picture(at: int = 40, **kw: Any) -> np.ndarray:
    return renderer(_inputs(**kw))(at)


def _change(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a.astype(int) - b.astype(int)).sum())


def test_no_effect_is_a_still_picture_and_not_a_problem() -> None:
    inputs = _inputs(chosen=())
    play = renderer(inputs)
    assert np.array_equal(play(0), play(40))
    assert STILL_NOTE not in inputs.notes


@pytest.mark.parametrize("effect", ["dust", "flicker", "cloud_shadow", "vignette", "snow", "rain", "beam"])
def test_a_ticked_effect_changes_the_picture(effect: str) -> None:
    assert not np.array_equal(_picture(chosen=(effect,)), _picture(chosen=()))


@pytest.mark.parametrize("effect", ["flicker", "vignette", "snow", "rain", "beam"])
def test_the_strength_grows(effect: str) -> None:
    still = _picture(chosen=())
    low, normal, high = (_change(_picture(chosen=(effect,), strength=k), still) for k in (0.25, 1.0, 1.75))
    assert low < normal < high


def test_the_order_of_the_ticks_changes_nothing() -> None:
    a = _picture(chosen=tuple(normalize(["vignette", "dust", "beam"])))
    b = _picture(chosen=tuple(normalize(["beam", "vignette", "dust"])))
    assert np.array_equal(a, b)


def test_known_ids_only_and_the_snow_wins_over_the_rain() -> None:
    assert normalize(["rain", "nothing", "snow", "dust", "dust"]) == ["dust", "snow"]


def test_the_survey_says_what_the_drawing_cannot_play() -> None:
    inputs = _inputs(survey=True, decor_text="a dim beam of light")
    renderer(inputs)
    assert inputs.seen is not None
    automatic, unavailable = inputs.seen
    assert automatic == ["beam"]
    assert "water" in unavailable and "beam" not in unavailable
    assert set(unavailable) <= set(EFFECT_IDS)


def test_the_protected_zones_are_left_alone() -> None:
    keep = [(0.5, 0.5, 0.1)]
    picture = ray(room())
    inputs = {"recipe": "living_scene", "images": {"scene": picture}, "protect": keep}
    play = _picture(chosen=("vignette", "snow", "flicker"), strength=1.75, **inputs)
    assert np.array_equal(play[H // 2, W // 2], _picture(chosen=(), **inputs)[H // 2, W // 2])


def test_without_zones_the_reason_is_to_protect_the_characters() -> None:
    inputs = _inputs(recipe="living_scene", images={"scene": room()}, survey=True)
    renderer(inputs)
    assert inputs.seen is not None
    assert inputs.seen[1]["water"] == "Protégez d'abord les personnages."


def test_an_unchosen_scene_is_stored_as_before(tmp_path: Path) -> None:
    assert "effects" not in SceneChoice(mode="2d").model_dump(mode="json")
    save_choices(tmp_path, Choices(scenes={"0": SceneChoice(effects=[])}))
    assert load_choices(tmp_path).scenes["0"].effects == []


def test_what_was_seen_is_forgotten_when_the_drawing_changes(tmp_path: Path) -> None:
    write_seen(tmp_path, 0, ["dust"], {})
    assert read_seen(tmp_path, 0) is not None
    assert read_seen(tmp_path, 1) is None
