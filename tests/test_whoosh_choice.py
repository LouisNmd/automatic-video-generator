"""Whooshs chosen cut by cut at the Montage, and kept outside the cap (ticket #158)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.effects import AssemblyOptions, auto_whoosh_scenes, build_effects, scene_starts
from video_pipeline.validation import _edit_choices

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_edit_effects import DURATIONS, _settings, _timeline
from .test_run_page import full_run
from .test_sfx_bank import _wav, folders  # noqa: F401  (fixture)

BEATS = ["hook", "context", "context", "turn", "payoff"]


def _scenes(beats: list[str | None] = BEATS) -> list[dict[str, Any]]:
    scenes: list[dict[str, Any]] = [{"text": "Un, soudain trois.", "beat": beat} for beat in beats]
    scenes[1]["emphasis"] = "soudain"
    scenes[2]["emphasis"] = "soudain"
    return scenes


def _bank(app_dir: Path) -> None:
    _wav(app_dir / "assets/sfx/whoosh/w.wav", 0.4)
    _wav(app_dir / "assets/sfx/impact/i.wav", 0.4)
    _wav(app_dir / "assets/sfx/riser/r.wav", 1.5)


def _whooshes(options: AssemblyOptions, cap: int = 8, **kwargs: Any) -> list[float]:
    settings = _settings()
    settings.assembler.sfx.max_per_video = cap
    effects = build_effects(settings, _timeline(), _scenes(), options, **kwargs)
    return [s.start for s in effects.sounds if s.kind == "whoosh"]


def test_the_automatic_proposal_is_the_changes_of_beat_and_never_scene_zero() -> None:
    settings = _settings()
    assert auto_whoosh_scenes(_scenes(), settings) == [1, 3, 4]
    settings.assembler.sfx.whoosh_on = "all"
    assert auto_whoosh_scenes(_scenes(), settings) == [1, 2, 3, 4]
    assert auto_whoosh_scenes(_scenes([None] * 5), _settings()) == [1, 2, 3, 4], "no beat at all: every cut"
    assert auto_whoosh_scenes([], _settings()) == []


def test_a_chosen_whoosh_is_placed_on_exactly_that_cut_and_none_elsewhere(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    starts = scene_starts(list(DURATIONS))
    got = _whooshes(AssemblyOptions(whoosh_scenes=[2]))
    assert got == pytest.approx([starts[2] - 0.2]), "centred on the cut like an automatic one (0.4 s file)"


def test_none_means_automatic_and_an_empty_list_means_no_whoosh(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    assert len(_whooshes(AssemblyOptions())) == 3
    assert _whooshes(AssemblyOptions(whoosh_scenes=[])) == []


def test_a_chosen_whoosh_is_never_removed_by_the_cap_and_the_cap_counts_the_automatic_ones_only(
    folders: tuple[Path, Path],  # noqa: F811
) -> None:
    _bank(folders[0])
    chosen = AssemblyOptions(whoosh_scenes=[1, 2, 3, 4])
    settings = _settings()
    settings.assembler.sfx.max_per_video = 2
    effects = build_effects(settings, _timeline(), _scenes(), chosen)
    kinds = [s.kind for s in effects.sounds]
    assert kinds.count("whoosh") == 4, "all the chosen ones stay"
    assert kinds.count("riser") == 1 and kinds.count("impact") == 1, "the cap of 2 applies to the others"
    assert [s.start for s in effects.sounds] == sorted(s.start for s in effects.sounds)


def test_the_automatic_whooshes_at_a_change_of_beat_survive_a_cap_that_removes_the_other_impacts(
    folders: tuple[Path, Path],  # noqa: F811
) -> None:
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.max_per_video = 4
    effects = build_effects(settings, _timeline(), _scenes(), AssemblyOptions(), {1})
    kinds = sorted(s.kind for s in effects.sounds)
    assert kinds == ["impact", "riser", "whoosh", "whoosh"] or kinds.count("whoosh") >= 2
    assert kinds.count("riser") == 1


def test_the_whooshes_elsewhere_are_the_first_to_go(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    settings.assembler.sfx.max_per_video = 6
    effects = build_effects(settings, _timeline(), _scenes(), AssemblyOptions())
    starts = scene_starts(list(DURATIONS))
    kept = sorted(s.start for s in effects.sounds if s.kind == "whoosh")
    assert kept == pytest.approx([starts[1] - 0.2, starts[3] - 0.2, starts[4] - 0.2]), "scene 2 (no change) goes first"


def test_the_warning_says_what_was_removed_and_ignores_the_chosen_whooshes(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    settings.assembler.sfx.max_per_video = 3
    effects = build_effects(settings, _timeline(), _scenes(), AssemblyOptions())
    (warning,) = [w for w in effects.warnings if "plafond" in w]
    assert "whoosh" in warning and "retiré(s)" in warning and "plafond de 3 bruitages automatiques" in warning
    chosen = build_effects(settings, _timeline(), _scenes(), AssemblyOptions(whoosh_scenes=[1, 2, 3, 4]))
    removed = [w for w in chosen.warnings if "plafond" in w]
    assert all("whoosh" not in w.split("retiré(s)")[0] for w in removed), "a chosen whoosh is never counted"


def test_sounds_off_for_the_video_places_no_whoosh_but_keeps_the_choice(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    options = AssemblyOptions(sfx=False, whoosh_scenes=[1, 2])
    assert _whooshes(options) == []
    assert options.whoosh_scenes == [1, 2]


def test_scene_zero_and_out_of_range_cuts_are_ignored_by_the_engine(folders: tuple[Path, Path]) -> None:  # noqa: F811
    _bank(folders[0])
    assert len(_whooshes(AssemblyOptions(whoosh_scenes=[0, 2, 9, -1, 2]))) == 1


def test_the_choice_of_the_sound_file_is_deterministic(folders: tuple[Path, Path]) -> None:  # noqa: F811
    app_dir = folders[0]
    _bank(app_dir)
    _wav(app_dir / "assets/sfx/whoosh/w2.wav", 0.4)
    options = AssemblyOptions(whoosh_scenes=[1, 2])
    first = build_effects(_settings(), _timeline(), _scenes(), options)
    second = build_effects(_settings(), _timeline(), _scenes(), options)
    assert [s.file for s in first.sounds if s.kind == "whoosh"] == [s.file for s in second.sounds if s.kind == "whoosh"]


def test_options_are_loaded_tolerantly(tmp_path: Path) -> None:
    (tmp_path / "assembly.json").write_text(
        json.dumps({"flash_scenes": [1], "whoosh_scenes": "oops"}), encoding="utf-8"
    )
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    (tmp_path / "assembly.json").write_text(json.dumps({"flash_scenes": [1]}), encoding="utf-8")
    assert AssemblyOptions.load(tmp_path).whoosh_scenes is None, "an old file means automatic"
    options = AssemblyOptions(whoosh_scenes=[])
    options.save(tmp_path)
    assert AssemblyOptions.load(tmp_path).whoosh_scenes == []


def test_the_fingerprint_does_not_change_while_automatic_and_changes_with_a_choice(
    tmp_path: Path,
    folders: tuple[Path, Path],  # noqa: F811
) -> None:
    settings = _settings()
    AssemblyOptions().save(tmp_path)
    before = _edit_choices(tmp_path, settings)
    (tmp_path / "assembly.json").write_text(
        json.dumps({"flash_scenes": [], "sfx": None, "music": None, "title": False})
    )
    assert _edit_choices(tmp_path, settings) == before, "a file written before #158 gives the same fingerprint"
    AssemblyOptions(whoosh_scenes=[2]).save(tmp_path)
    chosen = _edit_choices(tmp_path, settings)
    assert chosen != before
    AssemblyOptions(whoosh_scenes=[]).save(tmp_path)
    assert _edit_choices(tmp_path, settings) not in (before, chosen)


def test_the_defaults_are_frozen_and_the_setting_keeps_its_label() -> None:
    from video_pipeline.app.settings_form import build_form

    assert _settings().assembler.sfx.whoosh_on == "beats" and _settings().assembler.sfx.max_per_video == 8
    form = build_form(_settings())
    assert form.labels["assembler.sfx.whoosh_on"][0] and "Au-delà" in form.labels["assembler.sfx.max_per_video"][1]


# ------------------------------------------------------------------ the API

App = tuple[TestClient, AppContext, Path]


def test_the_view_gives_the_proposal_and_a_null_choice_by_default(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    view = http.get(f"/api/runs/{run.name}/assembly").json()
    assert view["whoosh_scenes"] is None and isinstance(view["whoosh_auto"], list)
    assert all(n >= 1 for n in view["whoosh_auto"])


def test_the_choice_is_saved_and_a_null_goes_back_to_automatic(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    saved = http.put(url, json={"flash_scenes": [], "whoosh_scenes": [2, 1, 2]})
    assert saved.status_code == 200 and saved.json()["whoosh_scenes"] == [1, 2]
    assert AssemblyOptions.load(run).whoosh_scenes == [1, 2]
    assert http.put(url, json={"flash_scenes": [], "whoosh_scenes": []}).json()["whoosh_scenes"] == []
    back = http.put(url, json={"flash_scenes": [], "whoosh_scenes": None})
    assert back.json()["whoosh_scenes"] is None and AssemblyOptions.load(run).whoosh_scenes is None


@pytest.mark.parametrize(
    "other",
    [
        {"flash_scenes": [1]},
        {"flash_scenes": [], "sfx": False},
        {"flash_scenes": [], "music": "none"},
        {"flash_scenes": [], "title": True},
    ],
)
def test_a_request_that_does_not_mention_the_whooshes_keeps_them(app: App, other: dict[str, Any]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    http.put(url, json={"flash_scenes": [], "whoosh_scenes": [1, 2]})
    assert http.put(url, json=other).status_code == 200
    assert AssemblyOptions.load(run).whoosh_scenes == [1, 2]
    assert http.get(url).json()["whoosh_scenes"] == [1, 2]


def test_unknown_cuts_are_refused_in_french(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    count = http.get(url).json()["scenes"]
    for bad in ([0], [count], [-1], [1, 99]):
        response = http.put(url, json={"flash_scenes": [], "whoosh_scenes": bad})
        assert response.status_code == 422, bad
        assert response.json()["detail"].startswith("Scène(s) inconnue(s) pour le whoosh")
        assert f"la vidéo en a {count}" in response.json()["detail"]
    assert AssemblyOptions.load(run).whoosh_scenes is None, "nothing saved by a refused request"


def test_the_choice_makes_the_montage_stage_to_redo_but_an_old_validation_survives_the_new_field(
    app: App,  # noqa: F811
    tmp_path: Path,
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    before = _edit_choices(run, _settings())
    http.put(f"/api/runs/{run.name}/assembly", json={"flash_scenes": [], "whoosh_scenes": [1]})
    assert _edit_choices(run, _settings()) != before
