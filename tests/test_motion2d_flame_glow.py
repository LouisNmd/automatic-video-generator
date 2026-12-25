"""« Lueur de la flamme »: the light of a found flame fades with the distance, the depth and the paint (#474)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d.candles import Flame
from video_pipeline.engines.motion2d.flame_glow import FlameGlow, Plane
from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import Decor, _protection

#: The drawing of the ticket at a third of its size; its flame is given, too small there to be surely found.
SCENE = Path(__file__).parent / "fixtures" / "lampe_scene.jpg"
LAMP = Flame(134, 974, 15, 39, True)
W, H = 1080, 1920


def _variation(picture: Image, glow: FlameGlow) -> np.ndarray:
    """How much each pixel varies over 4 seconds, as a share of its mean, at the size of the fixture."""
    seen = []
    for i in range(40):
        frame = picture.copy()
        glow.apply(frame, i / 10)
        seen.append(cv2.resize(frame, (360, 640), interpolation=cv2.INTER_AREA).astype(np.float32).mean(2))
    stack = np.stack(seen)
    return np.asarray((stack.max(0) - stack.min(0)) / np.maximum(stack.mean(0), 25))


def test_on_the_drawing_the_sleeve_moves_most_and_the_back_wall_hardly() -> None:
    picture = np.asarray(cv2.resize(cv2.imread(str(SCENE)), (W, H), interpolation=cv2.INTER_CUBIC), np.uint8)
    varied = _variation(picture, FlameGlow(picture, [LAMP], None))
    sleeve, face, wall = (float(varied[y0:y1, x0:x1].mean()) for x0, y0, x1, y1 in (
        (92, 280, 125, 340), (135, 80, 200, 140), (250, 200, 330, 300)
    ))  # fmt: skip
    assert 0.20 <= sleeve <= 0.30 and face <= 0.09 and wall < 0.03
    assert float(varied.mean()) <= 0.11


def _warm_and_cold() -> Image:
    picture = np.full((H, W, 3), (120, 130, 140), np.uint8)
    picture[:, : W // 2] = (60, 110, 190)
    return picture


def _mean_move(varied: np.ndarray, x: int, y: int) -> float:
    return float(varied[y - 8 : y + 8, x - 8 : x + 8].mean())


def test_the_warm_side_moves_more_than_the_cold_one_and_the_far_less_than_the_near() -> None:
    flame = Flame(W // 2 - 8, 940, 16, 40)
    picture = _warm_and_cold()
    varied = _variation(picture, FlameGlow(picture, [flame], None))
    assert _mean_move(varied, 120, 320) > 1.8 * _mean_move(varied, 240, 320)
    grey = np.full((H, W, 3), (120, 130, 140), np.uint8)
    depth: Plane = np.full((480, 270), 0.8, np.float32)
    depth[:, 135:] = 0.2  # the right half is far behind
    depth[240:300, 115:155] = 0.8  # the foot of the flame
    varied = _variation(grey, FlameGlow(grey, [flame], depth))
    assert _mean_move(varied, 120, 320) > 1.5 * _mean_move(varied, 240, 320)


def test_black_stays_black_and_many_flames_stay_as_calm_as_one() -> None:
    picture = np.zeros((H, W, 3), np.uint8)
    frame = picture.copy()
    FlameGlow(picture, [LAMP], None).apply(frame, 0.2)
    assert not frame.any()
    grey = np.full((H, W, 3), (120, 130, 140), np.uint8)
    one = _variation(grey, FlameGlow(grey, [Flame(532, 940, 16, 40)], None))
    many = _variation(grey, FlameGlow(grey, [Flame(432 + 20 * i, 940, 16, 40) for i in range(12)], None))
    assert many.max() <= one.max() + 0.01


def _candle_room() -> Image:
    from tests.test_motion2d_candles import candle, room

    return candle(room((90, 110, 140)), 540, 900)


def test_it_plays_by_itself_by_night_only_with_a_found_flame() -> None:
    night = Decor(_candle_room(), "a study at night", lit=True, survey=True)
    assert night.seen is not None and "flame_glow" in night.seen[0]
    day = Decor(_candle_room(), "a bright sunny morning, daylight", lit=True, survey=True)
    assert day.seen is not None and "flame_glow" not in day.seen[0]
    none = Decor(np.full((H, W, 3), (90, 110, 140), np.uint8), "a study at night", lit=True, survey=True,
                 chosen=("flame_glow",))  # fmt: skip
    assert none.flame_glow is None and none.seen is not None
    assert none.seen[1]["flame_glow"] == "Aucune flamme trouvée dans le dessin."


def test_alone_it_lights_in_step_with_the_halo_and_leaves_no_disc_around_a_protected_character() -> None:
    picture = _candle_room()
    free = Decor(picture, "a study at night", duration=4.0, chosen=("flame_glow",))
    keep = _protection(picture.shape, [(0.7, 0.47, 0.06)])
    held = Decor(picture, "a study at night", keep=keep, duration=4.0, chosen=("flame_glow",))
    for t in (0.2, 0.55):
        assert np.abs(free.frame(t).astype(int) - held.frame(t).astype(int)).max() <= 1
    frame = free.frame(0.2)
    assert not np.array_equal(frame, free.base) and np.array_equal(frame, free.frame(0.2))
    # Brighter when the halo of the flame is brighter.
    halo = Decor(picture, "a study at night", duration=4.0, chosen=("candles",))
    beside = (slice(880, 920), slice(590, 630))
    times = [i / 20 for i in range(40)]
    lit = [float(free.frame(t)[beside].mean()) for t in times]
    ring = [float(halo.frame(t)[beside].mean()) for t in times]
    assert np.corrcoef(lit, ring)[0, 1] > 0.9


def test_the_depth_asked_for_is_that_of_the_framed_picture() -> None:
    asked: list[tuple[int, ...]] = []

    def depth_of(picture: Image) -> None:
        asked.append(picture.shape)

    Decor(_candle_room(), "a study at night", chosen=("flame_glow",), depth_of=depth_of)
    Decor(_candle_room(), "a study at night", chosen=("candles",), depth_of=depth_of)
    assert asked == [(H, W, 3)]


def test_without_a_cached_map_and_without_computing_there_is_no_depth_and_no_model_is_read(tmp_path: Path) -> None:
    from video_pipeline.engines.motion2d.parallax import depth_map

    assert depth_map(np.zeros((H, W, 3), np.uint8), tmp_path, False) is None
