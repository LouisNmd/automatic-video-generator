"""« Taille du personnage » in the 2D engine (#278)."""

from __future__ import annotations

import numpy as np
import pytest

from video_pipeline.motion2d import ENGINE_VERSION
from video_pipeline.motion2d.table import CANVAS, subject_scale


def _mask(height: int, width: int) -> np.ndarray:
    mask = np.zeros((height + 2, width + 2), dtype=bool)
    mask[1:-1, 1:-1] = True
    return mask


def _share(mask: np.ndarray, framing: str, **kwargs: object) -> float:
    return subject_scale(mask, framing, **kwargs) * (mask.shape[0] - 2) / CANVAS.height  # type: ignore[arg-type]


@pytest.mark.parametrize(("framing", "expected"), [("medium", 0.60), ("wide", 0.38)])
def test_a_standing_character_is_bigger_than_before(framing: str, expected: float) -> None:
    assert _share(_mask(400, 100), framing) == pytest.approx(expected, abs=0.01)
    assert ENGINE_VERSION >= 7


@pytest.mark.parametrize(("size", "factor"), [("small", 0.85), ("large", 1.25), ("normal", 1.0)])
def test_the_size_of_a_scene_scales_the_height(size: str, factor: float) -> None:
    assert _share(_mask(400, 100), "medium", size=size) == pytest.approx(0.60 * factor, abs=0.01)


def test_the_head_stays_in_the_frame_and_the_width_fits() -> None:
    assert _share(_mask(400, 100), "medium", height=2.0) == pytest.approx(0.88 - 0.08, abs=0.01)
    wide = _mask(140, 100)
    assert subject_scale(wide, "medium", height=2.0) * 100 <= 0.95 * CANVAS.width + 1
