"""Whoosh only on the story's event boundaries (ticket #111)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.settings_form import build_form
from video_pipeline.effects import AssemblyOptions, build_effects, scene_starts

from .test_edit_effects import DURATIONS, _settings, _timeline
from .test_sfx_bank import _wav, folders  # noqa: F401  (fixture)


def _beats(names: list[str | None]) -> list[dict[str, Any]]:
    return [{"text": "Un deux.", "beat": name} for name in names]


def _whoosh_starts(settings: Any, scenes: list[dict[str, Any]]) -> list[float]:
    effects = build_effects(settings, _timeline(), scenes, AssemblyOptions())
    return sorted(s.start for s in effects.sounds if s.kind == "whoosh")


def _bank(app: Path) -> None:
    _wav(app / "assets/sfx/whoosh/w.wav", 0.4)


def test_the_default_is_a_whoosh_at_the_changes_of_beat_only(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    scenes = _beats(["hook", "hook", "context", "context", "turn"])
    assert _settings().assembler.sfx.whoosh_on == "beats", "the default is frozen here (#158)"
    assert len(_whoosh_starts(_settings(), scenes)) == 2
    everywhere = _settings()
    everywhere.assembler.sfx.whoosh_on = "all"
    assert len(_whoosh_starts(everywhere, scenes)) == len(DURATIONS) - 1


def test_five_beats_give_the_four_boundaries_in_beats_mode(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "beats"
    scenes = _beats(["hook", "context", "development", "turn", "payoff"])
    assert len(_whoosh_starts(settings, scenes)) == 4


def test_a_cut_inside_a_beat_has_no_whoosh_in_beats_mode(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "beats"
    scenes = _beats(["hook", "hook", "context", "context", "turn"])
    starts = scene_starts([s for s in DURATIONS])
    got = _whoosh_starts(settings, scenes)
    # Boundaries are before scenes 2 and 4; the whoosh peaks in the middle of its 0.4 s file.
    assert got == pytest.approx([starts[2] - 0.2, starts[4] - 0.2])


def test_a_missing_beat_keeps_the_whoosh(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "beats"
    assert len(_whoosh_starts(settings, _beats([None] * len(DURATIONS)))) == len(DURATIONS) - 1


def test_the_cut_instants_and_the_other_sounds_do_not_move(folders: tuple[Path, Path]) -> None:  # noqa: F811
    app, _ = folders
    _bank(app)
    _wav(app / "assets/sfx/impact/i.wav", 0.4)
    _wav(app / "assets/sfx/riser/r.wav", 1.5)
    scenes = _beats(["hook", "context", "context", "turn", "payoff"])
    everything = build_effects(_settings(), _timeline(), scenes, AssemblyOptions(flash_scenes=[2]))
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "beats"
    fewer = build_effects(settings, _timeline(), scenes, AssemblyOptions(flash_scenes=[2]))
    other = lambda e: [(s.kind, s.start) for s in e.sounds if s.kind != "whoosh"]  # noqa: E731
    assert other(everything) == other(fewer)


def test_the_setting_is_offered_with_a_french_choice() -> None:
    form = build_form(_settings())
    assert form.choices["assembler.sfx.whoosh_on"]["beats"].startswith("Seulement")
    assert "assembler.sfx.whoosh_on" in form.labels
