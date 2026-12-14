"""A cap on the sounds of a video, kept by priority (ticket #112)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from video_pipeline.effects import AssemblyOptions, build_effects
from video_pipeline.timeline import Timeline

from .test_edit_effects import DURATIONS, _settings, _timeline
from .test_sfx_bank import _wav, folders  # noqa: F401  (fixture)


def _bank(app: Path) -> None:
    _wav(app / "assets/sfx/whoosh/w.wav", 0.4)
    _wav(app / "assets/sfx/impact/i.wav", 0.4)
    _wav(app / "assets/sfx/riser/r.wav", 1.5)


def _scenes() -> list[dict[str, Any]]:
    scenes = [{"text": "Un, soudain trois.", "beat": "turn" if i == 3 else "context"} for i in range(len(DURATIONS))]
    scenes[1]["emphasis"] = "soudain"
    scenes[2]["emphasis"] = "soudain"
    return scenes


def _kinds(timeline: Timeline, max_per_video: int, essential: set[int] | None = None) -> list[tuple[str, float]]:
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    settings.assembler.sfx.max_per_video = max_per_video
    effects = build_effects(settings, timeline, _scenes(), AssemblyOptions(), essential)
    return [(s.kind, s.start) for s in effects.sounds]


def test_without_a_cap_reached_nothing_is_removed(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    sounds = _kinds(_timeline(), 99)
    assert [k for k, _ in sounds].count("whoosh") == len(DURATIONS) - 1
    assert [k for k, _ in sounds].count("impact") == 2 and [k for k, _ in sounds].count("riser") == 1


def test_the_cap_is_respected_and_the_whooshes_of_the_changes_of_beat_come_before_the_other_impacts(
    folders: tuple[Path, Path],  # noqa: F811
) -> None:
    _bank(folders[0])
    sounds = _kinds(_timeline(), 4)
    kinds = [k for k, _ in sounds]
    assert len(sounds) == 4
    # The riser, then the two whooshes at a change of beat (before and after the turn), then one other impact (#158).
    assert kinds.count("riser") == 1 and kinds.count("whoosh") == 2 and kinds.count("impact") == 1


def test_the_riser_then_the_essential_impact_are_the_last_to_go(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    tl = _timeline()
    two = _kinds(tl, 2, essential={2})
    assert sorted(k for k, _ in two) == ["impact", "riser"]
    impact_start = next(start for kind, start in two if kind == "impact")
    scene_2 = tl.scenes[2]
    assert scene_2.words[0].start - 0.05 <= impact_start + 0.0 <= scene_2.words[-1].end
    assert [k for k, _ in _kinds(tl, 1, essential={2})] == ["riser"]
    assert _kinds(tl, 0) == []


def test_a_warning_says_how_many_sounds_were_removed(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    settings.assembler.sfx.max_per_video = 3
    effects = build_effects(settings, _timeline(), _scenes(), AssemblyOptions())
    assert any("plafond de 3" in w for w in effects.warnings)
