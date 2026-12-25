"""The dust is seen where the light touches it (#478): three planes, no grain appears from nowhere."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d.candles import find_flames
from video_pipeline.engines.motion2d.dust import PLANS, Dust, light_map
from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import Decor, _protection

SCENE = Path(__file__).parent / "fixtures" / "lampe_scene.jpg"
LAMP = (142.0, 993.0)
W, H = 1080, 1920


def _drawing() -> Image:
    return np.asarray(cv2.resize(cv2.imread(str(SCENE)), (W, H), interpolation=cv2.INTER_CUBIC), np.uint8)


def _halves() -> Image:
    picture = np.full((H, W, 3), 8, np.uint8)
    picture[:, W // 2 :] = 200
    return picture


def test_little_of_the_added_light_falls_in_the_shadow() -> None:
    picture = _drawing()
    assert any(abs(f.x - LAMP[0]) < 20 for f in find_flames(picture))
    dust = Dust(picture, [LAMP], [LAMP], day=False)
    shadow = cv2.resize(dust.lit, (W, H)) < 0.2
    total = dark = 0.0
    for i in range(24):
        layer = dust.layer(i / 3).astype(np.float64)
        total, dark = total + layer.sum(), dark + layer[shadow].sum()
    assert dark / total < 0.22


def test_the_black_half_gets_nearly_nothing() -> None:
    dust = Dust(_halves(), [], [], day=False)
    layer = sum(dust.layer(float(t)).astype(np.float64) for t in range(6))
    assert layer[:, : W // 2 - 100].sum() < 0.03 * layer.sum()


def test_a_small_white_object_is_no_source() -> None:
    picture = np.full((H, W, 3), 30, np.uint8)
    cv2.rectangle(picture, (500, 900), (560, 980), (250, 250, 250), -1)
    assert light_map(picture, []).max() < 0.2


def test_no_grain_jumps_nor_appears_over_eight_seconds() -> None:
    picture = _drawing()
    dust = Dust(picture, [LAMP], [LAMP], day=False)
    for plane in dust.planes:
        before = dust._grains(plane, 0.0)
        for i in range(1, 8 * 30):
            now = dust._grains(plane, i / 30)
            moved = np.hypot(now[0] - before[0], now[1] - before[1])
            seen = (before[2] > 0.02) | (now[2] > 0.02)
            assert moved[seen].max(initial=0) < 6  # no wrap while a grain shows
            assert np.abs(now[2] - before[2]).max() < 0.12  # it fades, never switches
            before = now


def test_three_planes_from_far_to_near() -> None:
    counts, radii, _blurs, _opacities, speeds = zip(*PLANS, strict=True)
    assert list(counts) == sorted(counts, reverse=True)
    assert list(radii) == sorted(radii)
    assert list(speeds) == sorted(speeds)
    assert len(Dust(_halves(), [], [], day=False).planes) == 3


def test_intensity_changes_the_number_and_brightness_not_the_speed() -> None:
    low, high = (Dust(_halves(), [], [], day=False, strength=s).planes for s in (0.5, 1.33))
    for small, large in zip(low, high, strict=True):
        assert small[0].size < large[0].size
        assert small[10] < large[10] and small[11] == large[11]


def test_protected_zones_let_the_dust_pass_and_unticked_nothing_is_added() -> None:
    picture = _drawing()
    keep = _protection(picture.shape, [(0.5, 0.5, 0.3)])
    text = "a dusty study, lit by an oil lamp"
    bare = Decor(picture, text, chosen=("vignette",), keep=keep)
    dusty = Decor(picture, text, chosen=("vignette", "dust"), keep=keep)
    assert bare.dust is None
    added = dusty.frame(1.0).astype(int) - bare.frame(1.0).astype(int)
    assert added.min() >= 0 and added.sum() > 0
