"""A brief sound on the action of the first scene (#191)."""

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


def _scenes(trigger: str) -> list[dict[str, Any]]:
    scenes: list[dict[str, Any]] = [{"text": "Un, soudain trois.", "beat": "context"} for _ in DURATIONS]
    scenes[0]["staging"] = {"trigger": trigger}
    return scenes


def _impacts(timeline: Timeline, trigger: str, options: AssemblyOptions, cap: int = 99) -> tuple[list[float], Any]:
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "none"
    settings.assembler.sfx.max_per_video = cap
    effects = build_effects(settings, timeline, _scenes(trigger), options)
    return [s.start for s in effects.sounds if s.kind == "impact"], effects


def test_the_action_of_the_first_scene_gets_a_brief_impact(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    tl = _timeline()
    starts, _ = _impacts(tl, "trois", AssemblyOptions())
    word = next(w for w in tl.scenes[0].words if w.text.strip(",.").lower() == "trois")
    assert any(abs(s - max(0.0, word.start - 0.0)) < 0.5 for s in starts)
    assert min(starts) >= tl.scenes[0].words[0].start, "never before the first spoken word"


def test_it_can_be_turned_off(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    on, _ = _impacts(_timeline(), "trois", AssemblyOptions())
    off, _ = _impacts(_timeline(), "trois", AssemblyOptions(opening_sound=False))
    assert len(on) == len(off) + 1


def test_it_never_covers_the_first_spoken_word(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    starts, effects = _impacts(_timeline(), "Un", AssemblyOptions())
    assert starts == []
    assert any("bruitage d'ouverture" in w for w in effects.warnings)


def test_it_is_kept_first_when_the_cap_forces_a_choice(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    scenes = _scenes("trois")
    for scene in scenes[1:4]:
        scene["emphasis"] = "soudain"
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "none"
    settings.assembler.sfx.max_per_video = 1
    effects = build_effects(settings, _timeline(), scenes, AssemblyOptions())
    assert len(effects.sounds) == 1 and effects.sounds[0].start < _timeline().scenes[1].start


def test_it_stays_out_of_the_fingerprint_while_on() -> None:
    from video_pipeline.validation import _automatic_choices

    assert _automatic_choices(AssemblyOptions()) is not None
    assert "opening_sound" in (_automatic_choices(AssemblyOptions()) or set())
    assert "opening_sound" not in (_automatic_choices(AssemblyOptions(opening_sound=False)) or set())
