"""The layer checks on Louis's real drawings (the ones of the 2D engine prototype), no network.

The drawings live in ``tests/fixtures/dessins_louis/`` as the original JPEG files. Each test states what the engine does
with them *today*.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

from video_pipeline.layers import analysis, checks
from video_pipeline.layers.models import LayerKind

FIXTURES = Path(__file__).parent / "fixtures" / "dessins_louis"

# The JPEG files were never pushed (``*.jpg`` is in ``.gitignore``), so the CI cannot find them. Until they are added
# to the repository, the whole file is skipped rather than failing; it runs again by itself once the folder exists.
pytestmark = pytest.mark.skipif(
    not FIXTURES.is_dir(),
    reason="dessins réels de Louis absents de tests/fixtures/dessins_louis/ (jamais envoyés sur GitHub)",
)


def drawing(name: str) -> analysis.Image:
    return analysis.load_bgr(FIXTURES / f"{name}.jpg")


def codes(kind: LayerKind, name: str) -> list[tuple[str, bool]]:
    return [(r.code, r.soft) for r in checks.check_layer(kind, drawing(name))]


def test_the_subject_holding_the_cat_is_accepted() -> None:
    assert codes("standing", "sujet_chat") == []


@pytest.mark.parametrize("name", ["decor_rue", "decor_cloture"])
def test_the_decors_with_a_green_sky_are_accepted(name: str) -> None:
    assert codes("decor", name) == []


def test_a_flat_green_sheet_left_as_a_decor_is_still_refused() -> None:
    import numpy as np

    sheet = np.zeros((320, 180, 3), np.uint8)
    sheet[:] = (0, 255, 0)
    sheet[120:200, 60:120] = (60, 60, 200)
    assert [r.code for r in checks.check_layer("decor", sheet)] == ["fond"]
