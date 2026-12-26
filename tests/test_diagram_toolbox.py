"""The drawing toolbox of the « schéma animé » (#511). It was compared pixel for pixel with the reference prototype
when it was ported; these tests hold its behaviour."""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
import pytest

from video_pipeline.engines.diagram import affine, background, camera, curves, frames, ink, lettering, palette, sprite


def _drawing() -> Any:
    random = np.random.default_rng(1)
    blocks = random.integers(0, 255, (32, 18, 3), dtype=np.uint8)
    return np.kron(blocks, np.ones((20, 20, 1), np.uint8))


def test_an_element_pops_from_nothing_to_its_size_past_it() -> None:
    assert curves.pop(0) == 0 and curves.pop(-1) == 0
    assert curves.pop(10) == pytest.approx(1)
    assert max(curves.overshoot(t / 100) for t in range(101)) > 1
    assert curves.overshoot(1) == pytest.approx(1)


def test_a_matrix_and_its_inverse_give_the_points_back() -> None:
    matrix = affine.compose(affine.transform(40, -30, 0.8, 27), affine.transform(5, 6, stretch_x=1.4))
    points = np.array([[0.0, 0.0], [100.0, -250.0], [1080.0, 1920.0]])
    back = affine.apply(affine.invert(matrix), affine.apply(matrix, points))
    assert np.abs(back - points).max() < 1e-9
    assert affine.scale_of(affine.transform(scale=0.5)) == pytest.approx(0.5)


def test_an_arrow_grows_to_its_tip() -> None:
    path = np.array([[100.0, 500.0], [900.0, 500.0]])
    empty = np.zeros((1000, 1000, 3), np.uint8)
    image = empty.copy()
    ink.arrow(image, path, affine.transform(), 20, palette.YELLOW, until=0.0)
    assert np.array_equal(image, empty)
    ink.arrow(image, path, affine.transform(), 20, palette.YELLOW)
    assert tuple(image[500, 890]) == palette.YELLOW
    half = ink.portion(path, 0.0, 0.5)
    assert half is not None and half[-1][0] == pytest.approx(500)


def test_a_label_goes_on_two_lines_then_shrinks_down_to_its_floor() -> None:
    one = lettering.label("RÉSULTAT", 72)
    two = lettering.label("LE VERRE TEINT LA LUMIÈRE", 84, max_width=420)
    assert len(one.lines) == 1 and len(two.lines) == 2
    shrunk = lettering.label("NICCOLÒ", 120, max_width=300)
    floor = lettering.label("NICCOLÒ", 120, max_width=10, min_size=60)
    assert shrunk.width < lettering.label("NICCOLÒ", 120).width
    assert shrunk.width - 2 * 11 - 9 <= 300
    assert floor.width == lettering.label("NICCOLÒ", 60, max_width=900).width


def test_the_name_of_a_colour_takes_it_and_the_ink_stays_readable() -> None:
    red, black = lettering.label("ROUGE"), lettering.label("NOIR")
    colours = {tuple(pixel[:3]) for pixel in red.levels[0].reshape(-1, 4)}
    assert palette.RED in colours and palette.CREAM in colours
    assert palette.CREAM in {tuple(pixel[:3]) for pixel in black.levels[0].reshape(-1, 4)}


def test_labels_of_a_group_share_one_size() -> None:
    short, long = lettering.matching_labels(["UN", "UN MOT BIEN PLUS LONG"], 56, 300, 34, lambda _: palette.CREAM)
    assert short.levels[0].shape[0] < long.levels[0].shape[0] or long.width <= 320


def test_a_missing_font_is_an_error_in_french() -> None:
    with pytest.raises(lettering.FontMissingError, match="Police introuvable"):
        lettering.font("assets/fonts/Absente.ttf")


def test_the_same_image_in_the_same_frame_gives_the_same_pixels() -> None:
    drawing = _drawing()
    card = frames.framed(drawing, (0, 0, 360, 640), 270, 480)
    assert np.array_equal(frames.framed_again(card, drawing).levels[0], card.levels[0])
    assert not np.array_equal(frames.framed_again(card, drawing[::-1].copy()).levels[0], card.levels[0])
    assert card.levels[0][0, 0, 3] == 0 and card.visible == (300, 510)


def test_a_sprite_is_halved_when_drawn_small_and_added_as_light() -> None:
    one = sprite.Sprite(np.full((400, 400, 4), 255, np.uint8))
    frame = np.zeros((500, 500, 3), np.uint8)
    sprite.paste(frame, one, affine.transform(250, 250, 0.1))
    assert len(one.levels) > 2 and frame[250, 250, 0] == 255 and frame[10, 10, 0] == 0
    sprite.paste(frame, one, affine.transform(250, 250, 0.5), opacity=0.0)
    assert frame[200, 200, 0] == 0


@pytest.fixture(scope="module")
def tile() -> Any:
    return background.tile(palette.THEMES["night"])


@pytest.mark.slow
@pytest.mark.parametrize("zoom", [0.2, 0.6, 1.0])
def test_the_background_repeats_without_end(tile: Any, zoom: float) -> None:
    backdrop = background.Backdrop(tile)

    def view(x: float, y: float) -> Any:
        return backdrop.view(affine.compose(affine.transform(540, 800, zoom), affine.transform(-x, -y)))

    here, further = view(37, 91), view(37 + background.TILE_SIDE * 3, 91 - background.TILE_SIDE * 2)
    assert np.abs(here.astype(int) - further.astype(int)).max() <= 1
    level = backdrop.tile.level(sprite.level_for(zoom))[0]
    ratio = tile.shape[0] / level.shape[0]
    matrix = affine.compose(affine.transform(540, 800, zoom), affine.transform(-37, -91))
    matrix = affine.compose(matrix, np.array([[ratio, 0, (ratio - 1) / 2], [0, ratio, (ratio - 1) / 2]]))
    wrapped = cv2.warpAffine(level, matrix, (1080, 1920), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    assert np.abs(here.astype(int) - wrapped.astype(int)).max() <= 1


@pytest.mark.slow
def test_looking_far_and_wide_keeps_one_window_per_halving(tile: Any) -> None:
    backdrop = background.Backdrop(tile)
    for i in range(200):
        backdrop.view(affine.transform(-9000 + 91 * i, 7000 - 77 * i), (270, 480))
    assert list(backdrop.extended) == [0]
    assert backdrop.extended[0].nbytes < 3 * 2600 * 2900


def _camera() -> camera.Camera:
    poses = [
        camera.Pose(0, 0, 1.0, drift_x=8, drift_zoom=0.02),
        camera.Pose(900, 1500, 0.6, 2, drift_y=6, start=1.6),
    ]
    return camera.Camera(poses, [camera.Move(1.0, 1.6, 0.3)])


def test_the_camera_never_jumps_and_arrives_on_its_pose() -> None:
    shot = _camera()
    times = [i / camera.FPS for i in range(120)]
    aimed = np.array([shot.pose(t) for t in times])
    steps = np.abs(np.diff(aimed, axis=0))
    still = [i for i, t in enumerate(times[:-1]) if not 1.0 <= t <= 1.6]
    assert steps[still, :2].max() < 3
    assert shot.pose(1.6) == pytest.approx([900, 1500, math.log(0.6), 2])
    assert affine.apply(shot.matrix(0.0), (0, 0))[0] == pytest.approx(camera.ANCHOR)


def test_only_a_moving_view_is_blurred() -> None:
    shot = _camera()
    drawn: list[float] = []

    def draw(t: float) -> Any:
        drawn.append(t)
        return np.zeros((camera.HEIGHT, camera.WIDTH, 3), np.uint8)

    camera.motion_blur(draw, shot.matrix, 0.5)
    assert drawn == [0.5]
    camera.motion_blur(draw, shot.matrix, 1.3)
    assert len(drawn) > 5


def test_the_thread_setting_of_opencv_is_put_back() -> None:
    before = cv2.getNumThreads()
    with camera.single_thread():
        assert cv2.getNumThreads() == 1
    assert cv2.getNumThreads() == before
