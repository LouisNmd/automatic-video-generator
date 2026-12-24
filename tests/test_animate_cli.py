"""The ``animate`` command takes the scenes to animate, or ``--all``."""

from __future__ import annotations

import pytest

from video_pipeline.app.cli import build_parser


def test_animate_without_scenes_keeps_the_stored_selection() -> None:
    args = build_parser().parse_args(["animate", "output/run"])
    assert args.scenes is None
    assert args.all_scenes is False


def test_animate_scene_is_repeatable() -> None:
    args = build_parser().parse_args(["animate", "output/run", "--scene", "1", "-s", "3"])
    assert args.scenes == [1, 3]


def test_animate_all_clears_the_selection() -> None:
    args = build_parser().parse_args(["animate", "output/run", "--all"])
    assert args.all_scenes is True


def test_scene_and_all_cannot_be_mixed() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["animate", "output/run", "--all", "--scene", "1"])
