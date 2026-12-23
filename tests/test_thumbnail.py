import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from video_pipeline.motion2d import thumbnail as th
from video_pipeline.motion2d.parallax import Measured
from video_pipeline.publishing import cover
from video_pipeline.title_engine import Chosen, TitlesFile

from .conftest import requires_ffmpeg

SCRIPT: dict[str, Any] = {"scenes": [{"text": "x", "shot": {"frame": "f", "characters": ["a"]}}]}


def _blank(value: int = 60) -> np.ndarray:
    return np.full((1920, 1080, 3), value, np.uint8)


def _box(x: int, y: int, w: int, h: int) -> np.ndarray:
    mask = np.zeros((1920, 1080), np.uint8)
    mask[y : y + h, x : x + w] = 1
    return mask


@pytest.mark.parametrize("scale", [1.0, 1.7])
def test_the_outline_keeps_its_width_whatever_the_enlargement(scale: float) -> None:
    mask = _box(440, 700, 200, 400)
    matrix = np.float32([[scale, 0, 540 * (1 - scale)], [0, scale, 900 * (1 - scale)]])
    out = th.stick(_blank(0), _blank(100), mask, matrix)
    row = out[900, :540, 0]
    assert abs(int((row > 177).sum()) - th.OUTLINE) <= 1  # white, halfway to the character's grey
    assert not (th.stick(_blank(0), _blank(100), mask, matrix, outline=False) > 177).any()


def test_a_close_up_never_shows_the_bottom_of_a_cut_body() -> None:
    for box in [(340, 600, 400, 800), (340, 900, 700, 750), (440, 300, 300, 1300)]:
        for style in "BC":
            found = th.framing(box, style)
            if found is not None:
                assert found.top + box[3] * found.scale >= 1920 + th.BELOW - 1
                assert 240 <= found.top <= th.LOWEST_HEAD_Y[style]
    assert th.framing((0, 900, 1080, 200), "B") is None


@pytest.mark.parametrize(
    ("characters", "mask", "ready"),
    [
        (0, _box(100, 100, 100, 100), True),
        (1, _box(0, 0, 1080, 1200), True),
        (1, _box(0, 0, 1, 1) * 0, True),
        (1, _box(100, 100, 100, 100), False),
    ],
)
def test_no_outline_without_a_character_to_trust(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, characters: int, mask: np.ndarray, ready: bool
) -> None:
    monkeypatch.setattr(th, "models_available", lambda: ready)
    monkeypatch.setattr(th, "measure", lambda picture, cache: Measured(mask, np.zeros((480, 270)), picture))
    picture = _blank()
    image, info = th.make_background(picture, characters, cover.Choices(), tmp_path)
    assert not info.figure and info.style == "A" and info.note and np.array_equal(image, picture)


def test_title_lines() -> None:
    assert cover.title_lines("La lumière piégée.") == ["LA LUMIÈRE", "PIÉGÉE"]
    assert cover.title_lines("L’or d'Égypte 😨")[0].startswith("L’OR")
    assert "\\" not in cover.clean_title("{\\fs900}oui") and "{" not in cover.clean_title("{\\fs900}oui")
    assert cover.title_lines("un\ndeux trois") == ["UN", "DEUX TROIS"]
    assert len(cover.title_lines("2 000 ans")) <= 2 and "2 000" in " ".join(cover.title_lines("2 000 ans"))
    assert cover.title_lines("Anticonstitutionnellement") == ["ANTICONSTITUTIONNELLEMENT"]
    assert cover.title_lines("") == []


def test_typed_text_wins_over_the_titles(tmp_path: Path) -> None:
    assert cover.text_of(tmp_path, cover.Choices()) == ""
    TitlesFile(chosen=Chosen(thumbnail="Des titres")).save(tmp_path)
    assert cover.text_of(tmp_path, cover.Choices()) == "Des titres"
    assert cover.text_of(tmp_path, cover.Choices(text="Tapé")) == "Tapé"
    (tmp_path / cover.COVER_CHOICE).write_text('{"scene": 3}', encoding="utf-8")
    assert cover.read_choices(tmp_path).scene == 3 and cover.read_choices(tmp_path).outline


@requires_ffmpeg
def test_a_new_title_keeps_the_background_and_a_new_drawing_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(th, "models_available", lambda: False)
    (tmp_path / "visuals").mkdir()
    cv2.imwrite(str(tmp_path / "visuals/scene_00.png"), _blank())
    th.create(tmp_path, SCRIPT, cover.Choices(text="Premier titre"))
    first = list((tmp_path / cover.BASE_DIR).glob("*.png"))
    th.create(tmp_path, SCRIPT, cover.Choices(text="Autre titre"))
    assert list((tmp_path / cover.BASE_DIR).glob("*.png")) == first
    choices = cover.read_choices(tmp_path)
    assert cover.up_to_date(tmp_path, SCRIPT, choices)
    cv2.imwrite(str(tmp_path / "visuals/scene_00.png"), _blank(90))
    assert not cover.up_to_date(tmp_path, SCRIPT, choices)


def test_the_title_stage_does_not_load_opencv() -> None:
    code = "import sys, video_pipeline.publishing.cover; print('cv2' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False", json.dumps(done.stderr[-500:])
