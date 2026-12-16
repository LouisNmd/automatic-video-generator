"""Real sound effects with variants (ticket #93): sources, choice of a variant, placement by real length, own sounds."""

from __future__ import annotations

import importlib.util
import itertools
import json
import math
import struct
import wave
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.assembler import Assembler
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions, build_effects, sfx_signature, sfx_variants

from .conftest import make_color_image, requires_ffmpeg
from .test_edit_effects import DURATIONS, _scenes, _settings, _timeline

SFX = Path("assets/sfx")
ALLOWED_LICENCES = {"CC0-1.0", "synthèse du dépôt"}


def _wav(path: Path, seconds: float, hz: float = 440.0, rate: int = 44100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * hz * n / rate))) for n in range(int(seconds * rate))
        )
        handle.writeframes(frames)
    return path


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """An app folder (resources) and a data folder (the user's own), both empty."""
    app, data = tmp_path / "app", tmp_path / "data"
    (app / "assets/sfx").mkdir(parents=True)
    (data / "assets/sfx").mkdir(parents=True)
    monkeypatch.setattr("video_pipeline.effects.resource_path", lambda rel: app / rel)
    monkeypatch.setattr("video_pipeline.effects.data_path", lambda rel: data / rel)
    return app, data


# ------------------------------------------------------------------ sources and licences


def _sources() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((SFX / "sources.json").read_text(encoding="utf-8"))
    return data


def test_every_shipped_sound_is_listed_with_an_allowed_licence_and_the_other_way_round() -> None:
    listed = {entry["file"] for entry in _sources()}
    on_disk = {str(p.relative_to(SFX)) for p in SFX.glob("*/*.wav")}
    assert listed == on_disk, "a file without an entry, or an entry without a file"
    for entry in _sources():
        assert entry["license"] in ALLOWED_LICENCES, entry
        for field in ("kind", "title", "source", "processing", "duration", "peak_seconds"):
            assert entry.get(field) not in (None, ""), (entry["file"], field)
        if entry["license"] == "CC0-1.0":
            assert entry["url"].startswith("https://") and entry["downloaded"], entry["file"]
        assert entry["file"].startswith(f"{entry['kind']}/")


def test_licences_file_mentions_every_sound() -> None:
    text = (SFX / "LICENSES.md").read_text(encoding="utf-8")
    assert all(entry["file"] in text for entry in _sources())


def test_the_plan_only_names_cc0_sounds_from_allowed_libraries() -> None:
    for item in json.loads((SFX / "plan.json").read_text(encoding="utf-8")):
        assert item["license"] == "CC0-1.0"
        assert item["url"].startswith(("https://bigsoundbank.com/", "https://kenney.nl/"))
        assert item["file"].startswith(f"{item['kind']}/")


def test_the_notes_match_the_real_files() -> None:
    for entry in _sources():
        with wave.open(str(SFX / entry["file"]), "rb") as handle:
            assert handle.getnframes() / handle.getframerate() == pytest.approx(entry["duration"], abs=0.01)
            assert handle.getnchannels() == 1 and handle.getframerate() == 44100 and handle.getsampwidth() == 2
        assert 0 <= entry["peak_seconds"] <= entry["duration"]


def test_the_whole_bank_stays_under_one_megabyte() -> None:
    assert sum(p.stat().st_size for p in SFX.glob("*/*.wav")) < 1_000_000


# ------------------------------------------------------------------ finding the variants


def test_the_shipped_bank_has_every_type() -> None:
    for kind in ("whoosh", "impact", "riser"):
        variants = sfx_variants(kind)  # type: ignore[arg-type]
        assert variants and all(v.path.exists() for v in variants)


def test_variants_are_sorted_and_read_their_real_length_and_peak(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/whoosh/b.wav", 0.8)
    _wav(app / "assets/sfx/whoosh/a.wav", 0.4)
    (app / "assets/sfx/sources.json").write_text(
        json.dumps([{"file": "whoosh/a.wav", "peak_seconds": 0.1}]), encoding="utf-8"
    )
    variants = sfx_variants("whoosh")
    assert [v.name for v in variants] == ["whoosh/a.wav", "whoosh/b.wav"]
    assert variants[0].duration == pytest.approx(0.4) and variants[0].peak == pytest.approx(0.1)
    assert variants[1].peak == pytest.approx(0.4), "no note: a whoosh peaks in its middle"


def test_a_riser_peaks_at_its_end_and_an_impact_on_its_first_instant_by_default(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/riser/r.wav", 2.0)
    _wav(app / "assets/sfx/impact/i.wav", 0.5)
    assert sfx_variants("riser")[0].peak == pytest.approx(2.0)
    assert sfx_variants("impact")[0].peak == 0.0


def test_the_users_folder_replaces_every_variant_of_the_app(folders: tuple[Path, Path]) -> None:
    app, data = folders
    for n in range(3):
        _wav(app / f"assets/sfx/whoosh/app_{n}.wav", 0.5)
    _wav(data / "assets/sfx/whoosh/mine_1.wav", 0.6)
    _wav(data / "assets/sfx/whoosh/mine_2.wav", 0.7)
    assert [v.path.name for v in sfx_variants("whoosh")] == ["mine_1.wav", "mine_2.wav"]


def test_the_former_single_file_of_the_user_is_one_variant(folders: tuple[Path, Path]) -> None:
    app, data = folders
    _wav(app / "assets/sfx/impact/app_1.wav", 0.5)
    _wav(data / "assets/sfx/impact.wav", 0.3)
    variants = sfx_variants("impact")
    assert [v.path for v in variants] == [data / "assets/sfx/impact.wav"]


def test_a_missing_type_gives_no_variant_and_a_warning(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/whoosh/w.wav", 0.5)
    assert sfx_variants("riser") == []
    effects = build_effects(_settings(), _timeline(), _scenes({1: "soudain"}), AssemblyOptions())
    assert any("« riser »" in w for w in effects.warnings) and any("« impact »" in w for w in effects.warnings)
    assert {s.kind for s in effects.sounds} == {"whoosh"}


# ------------------------------------------------------------------ choosing a variant


def _every_cut() -> Settings:
    """Settings with a whoosh on every cut: these tests are about the sounds, not about where they go (#158)."""
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    return settings


def _three_whooshes(app: Path) -> None:
    for n, seconds in enumerate((0.4, 0.6, 0.8)):
        _wav(app / f"assets/sfx/whoosh/w{n}.wav", seconds)
    _wav(app / "assets/sfx/impact/i.wav", 0.4)
    _wav(app / "assets/sfx/riser/r.wav", 1.5)


def test_variants_alternate_without_an_immediate_repetition_and_are_the_same_every_time(
    folders: tuple[Path, Path],
) -> None:
    _three_whooshes(folders[0])
    first = build_effects(_every_cut(), _timeline(), _scenes(), AssemblyOptions())
    again = build_effects(_every_cut(), _timeline(), _scenes(), AssemblyOptions())
    names = [s.file.name for s in first.sounds if s.kind == "whoosh" and s.file]
    assert names == ["w0.wav", "w1.wav", "w2.wav", "w0.wav"]
    assert all(a != b for a, b in itertools.pairwise(names))
    assert [(s.kind, s.start, s.file) for s in first.sounds] == [(s.kind, s.start, s.file) for s in again.sounds]


def test_two_variants_of_the_impact_alternate_by_time(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _three_whooshes(app)
    _wav(app / "assets/sfx/impact/j.wav", 0.4)
    effects = build_effects(
        _settings(), _timeline(), _scenes({1: "soudain", 3: "soudain"}), AssemblyOptions(flash_scenes=[2])
    )
    impacts = sorted((s for s in effects.sounds if s.kind == "impact"), key=lambda s: s.start)
    assert [s.file.name for s in impacts if s.file] == ["i.wav", "j.wav", "i.wav"]


def test_a_single_variant_works_everywhere(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/whoosh/only.wav", 0.5)
    effects = build_effects(_settings(), _timeline(), _scenes(), AssemblyOptions())
    assert {s.file.name for s in effects.sounds if s.file} == {"only.wav"}


# ------------------------------------------------------------------ placement by the real length


def test_a_whoosh_is_centred_on_the_cut_by_its_own_peak(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/whoosh/w.wav", 1.0)
    (app / "assets/sfx/sources.json").write_text(
        json.dumps([{"file": "whoosh/w.wav", "peak_seconds": 0.3}]), encoding="utf-8"
    )
    effects = build_effects(_every_cut(), _timeline(), _scenes(), AssemblyOptions())
    cuts = [sum(DURATIONS[:i]) for i in range(1, len(DURATIONS))]
    assert [s.start for s in effects.sounds] == pytest.approx([c - 0.3 for c in cuts])


def test_the_riser_peaks_exactly_on_the_cut_of_the_turn_whatever_its_length(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/riser/r.wav", 2.0)  # longer than the default setting
    longer = _timeline([3.0, 3.0, 3.0, 3.0, 3.0])
    settings = _settings()
    settings.assembler.sfx.riser_seconds = 2.0
    riser = next(s for s in build_effects(settings, longer, _scenes(turn=3)).sounds if s.kind == "riser")
    turn_cut = 9.0
    assert riser.start + (2.0 - riser.skip) == pytest.approx(turn_cut), "the peak of the file lands on the cut"
    short = _timeline([3.0, 3.0, 1.0, 3.0, 3.0])
    riser = next(s for s in build_effects(settings, short, _scenes(turn=3)).sounds if s.kind == "riser")
    assert riser.length == pytest.approx(1.0) and riser.skip == pytest.approx(1.0)
    assert riser.start + riser.length == pytest.approx(7.0), "cut at its beginning, still peaking on the cut"


def test_a_riser_whose_peak_is_not_its_end_is_placed_by_its_peak(folders: tuple[Path, Path]) -> None:
    app, _ = folders
    _wav(app / "assets/sfx/riser/r.wav", 2.0)
    (app / "assets/sfx/sources.json").write_text(
        json.dumps([{"file": "riser/r.wav", "peak_seconds": 1.2}]), encoding="utf-8"
    )
    longer = _timeline([3.0, 3.0, 3.0, 3.0, 3.0])
    riser = next(s for s in build_effects(_settings(), longer, _scenes(turn=3)).sounds if s.kind == "riser")
    assert riser.start + (1.2 - riser.skip) == pytest.approx(9.0)


# ------------------------------------------------------------------ the command and the fingerprint


def test_each_distinct_file_is_one_input_and_the_variants_are_placed(folders: tuple[Path, Path]) -> None:
    _three_whooshes(folders[0])
    effects = build_effects(_every_cut(), _timeline(), _scenes({1: "soudain"}), AssemblyOptions())
    cmd = Assembler(_every_cut()).build_command(
        [Path(f"{i}.png") for i in range(5)], DURATIONS, Path("v.mp3"), Path("c.ass"), Path("o.mp4"), effects=effects
    )
    inputs = [part for part in cmd if part.endswith(("w0.wav", "w1.wav", "w2.wav", "i.wav", "r.wav"))]
    assert len(inputs) == 5
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("adelay=") == len(effects.sounds)


def test_the_fingerprint_changes_only_when_the_sounds_change(folders: tuple[Path, Path]) -> None:
    app, data = folders
    _wav(app / "assets/sfx/whoosh/w.wav", 0.5)
    before = sfx_signature()
    assert sfx_signature() == before
    _wav(data / "assets/sfx/whoosh/mine.wav", 0.7)
    assert sfx_signature() != before


# ------------------------------------------------------------------ preparing the files


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("prepare_sfx", "scripts/prepare_sfx.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@requires_ffmpeg
def test_preparing_cuts_fades_converts_levels_and_writes_the_notes(tmp_path: Path) -> None:
    prepare = _script()
    sfx = tmp_path / "sfx"
    (sfx / "_originaux").mkdir(parents=True)
    _wav(sfx / "_originaux/a.wav", 2.0, rate=48000)
    _wav(sfx / "_originaux/b.wav", 2.0, hz=900, rate=48000)
    sfx.joinpath("sources.json").write_text("[]", encoding="utf-8")
    plan = [
        {"file": "whoosh/whoosh_01.wav", "kind": "whoosh", "title": "T1", "source": "S", "url": "https://x/1",
         "license": "CC0-1.0", "original": "a.wav", "trim": [0.5, 1.0]},
        {"file": "whoosh/whoosh_02.wav", "kind": "whoosh", "title": "T2", "source": "S", "url": "https://x/2",
         "license": "CC0-1.0", "original": "b.wav", "trim": [0.2, 0.8]},
        {"file": "impact/impact_01.wav", "kind": "impact", "title": "T3", "source": "S", "url": "https://x/3",
         "license": "CC0-1.0", "original": "missing.wav"},
    ]  # fmt: skip
    sfx.joinpath("plan.json").write_text(json.dumps(plan), encoding="utf-8")
    report = prepare.run(sfx, today="2026-12-11")
    assert any("à télécharger : missing.wav" in line for line in report)
    entries = {e["file"]: e for e in json.loads((sfx / "sources.json").read_text(encoding="utf-8"))}
    assert set(entries) == {"whoosh/whoosh_01.wav", "whoosh/whoosh_02.wav"}
    assert entries["whoosh/whoosh_01.wav"]["downloaded"] == "2026-12-11"
    for name, seconds in (("whoosh/whoosh_01.wav", 0.5), ("whoosh/whoosh_02.wav", 0.6)):
        with wave.open(str(sfx / name), "rb") as handle:
            assert (handle.getnchannels(), handle.getframerate(), handle.getsampwidth()) == (1, 44100, 2)
            assert handle.getnframes() / 44100 == pytest.approx(seconds, abs=0.02)
    peaks = [prepare._peak_db(sfx / n) for n in entries]
    assert peaks[0] == pytest.approx(peaks[1], abs=0.3), "the variants of a type have the same level"
    assert "whoosh/whoosh_01.wav" in (sfx / "LICENSES.md").read_text(encoding="utf-8")


# ------------------------------------------------------------------ a real render


@pytest.mark.slow
@requires_ffmpeg
def test_the_demo_renders_with_variants_and_the_duration_is_unchanged(tmp_path: Path) -> None:
    from video_pipeline.utils import probe_duration

    from .conftest import make_tone

    settings = Settings()
    settings.assembler.fps = 30
    settings.assembler.resolution = "270x480"  # same 9:16 ratio (#214)
    images = [make_color_image(tmp_path / f"s{i}.png", "red", "270x480") for i in range(len(DURATIONS))]
    voice = make_tone(tmp_path / "v.mp3", sum(DURATIONS))
    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n", encoding="utf-8")
    lengths = []
    for sfx_on in (False, True):
        settings.assembler.sfx.enabled = sfx_on
        effects = build_effects(settings, _timeline(), _scenes({1: "soudain"}), AssemblyOptions())
        out = tmp_path / f"o{sfx_on}.mp4"
        Assembler(settings).assemble(images, DURATIONS, voice, ass, out, effects=effects)
        lengths.append(probe_duration(out))
    assert lengths[0] == pytest.approx(lengths[1], abs=0.05)


def test_a_long_sound_of_the_user_is_warned_about_only_above_the_limit(folders: tuple[Path, Path]) -> None:
    from video_pipeline.effects import MAX_USER_SFX_SECONDS, AssemblyOptions, build_effects

    from .test_edit_effects import _scenes, _settings, _timeline

    _app, data = folders
    _wav(data / "assets/sfx/whoosh/exact.wav", MAX_USER_SFX_SECONDS)
    _wav(data / "assets/sfx/impact/long.wav", MAX_USER_SFX_SECONDS + 0.5)
    _wav(data / "assets/sfx/riser/ok.wav", 1.5)
    effects = build_effects(_settings(), _timeline(), _scenes(), AssemblyOptions())
    warned = [w for w in effects.warnings if "dure" in w]
    assert len(warned) == 1 and "long.wav" in warned[0] and "4.5 s" in warned[0] and "au-delà de 4 s" in warned[0]
