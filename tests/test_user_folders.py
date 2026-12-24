"""The user's own folders of sounds and music (ticket #150): search order, ``user:`` ids, levels, settings, API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.connectors import ffmpeg as ffmpeg_runner
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.sound import loudness, user_folders
from video_pipeline.engines.sound import music as music_module
from video_pipeline.engines.sound.music import credit_line, list_user_music, resolve_music, user_track
from video_pipeline.workflow import fingerprints

from .conftest import make_tone, requires_ffmpeg
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_music import shipped  # noqa: F401


def _mp3(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_a_folder_refused_by_macos_never_raises_and_says_what_to_do(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mine = tmp_path / "interdit"
    mine.mkdir()
    real = Path.iterdir

    def refuse(self: Path) -> Any:
        if self == mine:
            raise PermissionError(13, "Operation not permitted")
        return real(self)

    monkeypatch.setattr(Path, "iterdir", refuse)
    assert user_folders.listing(mine, (".wav",)) == ([], user_folders.NO_ACCESS)
    assert "Confidentialité et sécurité > Fichiers et dossiers" in user_folders.NO_ACCESS
    settings = Settings()
    settings.assembler.music_folder = str(mine)
    assert list_user_music(settings) == ([], user_folders.NO_ACCESS)


# ------------------------------------------------------------------ the music


def _music_settings(folder: Path) -> Settings:
    settings = Settings()
    settings.assembler.music_folder = str(folder)
    settings.assembler.music_path = str(folder / "no-single-file.mp3")
    return settings


def test_the_music_folder_is_listed_sorted_without_hidden_files_other_formats_or_sub_folders(tmp_path: Path) -> None:
    for name in ("b.mp3", "A.flac", "c.OGG", "d.m4a", "e.wav", ".cache.mp3", "notes.txt", "cover.jpg"):
        _mp3(tmp_path / name)
    _mp3(tmp_path / "sous" / "profond.mp3")
    tracks, note = list_user_music(_music_settings(tmp_path))
    assert [t.name for t in tracks] == ["A.flac", "b.mp3", "c.OGG", "d.m4a", "e.wav"]
    assert note == "" and tracks[0].id == "user:A.flac" and tracks[0].title == "A"


def test_more_than_200_files_are_cut_with_a_message(tmp_path: Path) -> None:
    for n in range(user_folders.MUSIC_LIMIT + 5):
        _mp3(tmp_path / f"m{n:03d}.mp3")
    tracks, note = list_user_music(_music_settings(tmp_path))
    assert len(tracks) == user_folders.MUSIC_LIMIT and "205" in note and "200" in note


def test_a_user_id_is_only_compared_with_the_list_never_joined_to_a_path(tmp_path: Path) -> None:
    folder = tmp_path / "musiques"
    _mp3(folder / "mon-morceau.mp3")
    _mp3(tmp_path / "secret.mp3")
    settings = _music_settings(folder)
    assert user_track(settings, "user:mon-morceau.mp3") is not None
    for bad in (
        "user:../secret.mp3",
        f"user:{tmp_path}/secret.mp3",
        "user:/etc/passwd",
        "user:..",
        "user:",
        "user:inconnu.mp3",
        "user:sous/x.mp3",
    ):
        assert user_track(settings, bad) is None, bad
        assert resolve_music(settings, bad).path is None


def test_a_user_track_resolves_without_credit_and_a_vanished_one_warns(tmp_path: Path) -> None:
    folder = tmp_path / "musiques"
    file = _mp3(folder / "mon-morceau.mp3")
    settings = _music_settings(folder)
    chosen = resolve_music(settings, "user:mon-morceau.mp3")
    assert chosen.path == file and chosen.personal and chosen.start == 0.0
    assert credit_line(chosen) is None
    file.unlink()
    gone = resolve_music(settings, "user:mon-morceau.mp3")
    assert (
        gone.path is None
        and gone.warning == "la musique « user:mon-morceau.mp3 » n'existe plus : musique par défaut utilisée"
    )
    settings.assembler.music_default = "user:mon-morceau.mp3"
    assert "n'existe plus" in (resolve_music(settings, None).warning or "")


def test_durations_are_read_once_per_unchanged_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []

    def probe(path: Path) -> float:
        calls.append(path)
        return 12.34

    monkeypatch.setattr("video_pipeline.engines.sound.music.probe_duration", probe)
    file = _mp3(tmp_path / "a.mp3")
    assert music_module.track_duration(file) == 12.3 and music_module.track_duration(file) == 12.3
    assert len(calls) == 1
    file.write_bytes(b"xy")  # another size: measured again
    music_module.track_duration(file)
    assert len(calls) == 2


def test_the_edit_fingerprint_follows_the_music_file_not_the_folder_setting(
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    run.mkdir()
    folder = tmp_path / "musiques"
    file = _mp3(folder / "a.mp3")
    settings = _music_settings(folder)
    plain = fingerprints._edit_choices(run, Settings())
    other_folder = Settings()
    other_folder.assembler.music_folder = str(tmp_path / "ailleurs")
    assert fingerprints._edit_choices(run, other_folder) == plain, "a folder setting alone changes no video"
    AssemblyOptions(music="user:a.mp3").save(run)
    first = fingerprints._edit_choices(run, settings)
    file.write_bytes(b"xyz")
    assert fingerprints._edit_choices(run, settings) != first


# ------------------------------------------------------------------ the level


def test_the_gain_brings_the_level_to_minus_20_bounded_and_never_clips() -> None:
    assert loudness.gain_for(-30.0, -12.0) == 10.0
    assert loudness.gain_for(-14.0, -3.0) == -6.0
    assert loudness.gain_for(-50.0, -30.0) == loudness.MAX_GAIN_DB
    assert loudness.gain_for(-3.0, -0.5) == loudness.MIN_GAIN_DB
    assert loudness.gain_for(-30.0, -6.0) == 5.0, "lowered so that the true peak stays under -1 dBTP"


def test_the_loudnorm_report_is_read_from_the_end_of_ffmpegs_output() -> None:
    report = 'noise\n[Parsed_loudnorm_0 @ 0x1] \n{\n\t"input_i" : "-23.50",\n\t"input_tp" : "-4.10"\n}\n'
    assert loudness.parse_loudnorm(report) == (-23.5, -4.1)
    assert loudness.parse_loudnorm('{"input_i": "-inf", "input_tp": "-inf"}') is None
    assert loudness.parse_loudnorm("nothing") is None


@requires_ffmpeg
def test_the_level_of_a_tone_is_measured_once_and_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loudness, "data_path", lambda rel: tmp_path / "data" / rel)
    tone = make_tone(tmp_path / "t.wav", 3)
    first = loudness.measure(tone)
    assert first is not None and -40 < first[0] < -5
    gain, warning = loudness.music_gain(tone)
    assert warning is None and loudness.MIN_GAIN_DB <= gain <= loudness.MAX_GAIN_DB
    cache = json.loads((tmp_path / "data/cache/loudness.json").read_text(encoding="utf-8"))
    assert len(cache) == 1
    monkeypatch.setattr(ffmpeg_runner.subprocess, "run", lambda *a, **k: pytest.fail("measured again"))
    assert loudness.measure(tone) == first


def test_a_failed_measure_means_no_gain_and_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loudness, "data_path", lambda rel: tmp_path / "data" / rel)
    broken = _mp3(tmp_path / "casse.mp3")
    monkeypatch.setattr(loudness, "ffmpeg", lambda: "/nonexistent/ffmpeg")
    assert loudness.music_gain(broken) == (
        0.0,
        "niveau de la musique casse.mp3 non mesuré : elle est utilisée telle quelle",
    )
    assert loudness.music_gain(tmp_path / "absent.mp3")[0] == 0.0


def test_the_gain_comes_before_the_volume_and_the_ducking(tmp_path: Path) -> None:
    music = _mp3(tmp_path / "m.mp3")
    args = (tmp_path / "video.mp4", tmp_path / "v.mp3", tmp_path / "o.mp4", 10.0, music)
    graph = Assembler(Settings()).build_mux_command(*args, music_gain_db=-6.5)
    text = graph[graph.index("-filter_complex") + 1]
    assert "volume=-6.5dB,volume=0.3" in text and text.index("volume=-6.5dB") < text.index("sidechaincompress")
    plain = Assembler(Settings()).build_mux_command(*args)
    assert "dB," not in plain[plain.index("-filter_complex") + 1]


# ------------------------------------------------------------------ the settings


def test_a_relative_folder_is_refused_in_french_and_an_absent_absolute_one_is_accepted(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    for values in ({"assembler": {"music_folder": "Musique"}},):
        refused = http.put("/api/settings", json={"values": values})
        assert refused.status_code == 422 and "chemin absolu attendu" in json.dumps(refused.json(), ensure_ascii=False)
    absent = str(workdir / "disque-debranche")
    ok = http.put("/api/settings", json={"values": {"assembler": {"music_folder": absent}}})
    assert ok.status_code == 200
    assert ok.json()["values"]["assembler"]["music_folder"] == absent


def test_the_music_folder_has_a_french_label_and_a_help(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    form = app[0].get("/api/settings/form").json()
    for path in ("assembler.music_folder",):
        label, help_text = form["labels"][path]
        assert label.startswith("Dossier de") and "pas copié" in help_text


def test_the_generic_folder_picker_answers_501_without_a_window_and_the_picked_path_with_one(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    assert http.post("/api/app/pick-folder").status_code == 501
    asked: list[str | None] = []
    ctx.pick_folder = lambda start: asked.append(start) or "/Users/moi/Musique"
    assert http.post("/api/app/pick-folder", json={"start": "~/rien"}).json() == {"path": "/Users/moi/Musique"}
    assert http.post("/api/app/pick-folder", json={"start": str(workdir)}).json()["path"]
    assert asked == [None, str(workdir)], "a start folder that does not exist is dropped"


def test_the_state_of_the_music_folder_is_told_in_french(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    http, _, _ = app
    nothing = http.get("/api/settings/folders").json()
    assert nothing["music"]["defined"] is False
    musics = tmp_path / "musiques"
    _mp3(musics / "a.mp3")
    http.put("/api/settings", json={"values": {"assembler": {"music_folder": str(musics)}}})
    state = http.get("/api/settings/folders").json()
    assert state["music"]["count"] == 1 and state["music"]["exists"] is True
    http.put("/api/settings", json={"values": {"assembler": {"music_folder": str(tmp_path / "absent")}}})
    gone = http.get("/api/settings/folders").json()["music"]
    assert gone["defined"] is True and gone["exists"] is False and "introuvable" in gone["message"]
    empty = tmp_path / "vide"
    empty.mkdir()
    http.put("/api/settings", json={"values": {"assembler": {"music_folder": str(empty)}}})
    assert "Aucune musique trouvée" in http.get("/api/settings/folders").json()["music"]["message"]


def test_the_music_list_and_the_audio_know_only_the_files_of_the_folder(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    http, _, _ = app
    folder = tmp_path / "musiques"
    make_tone(
        folder.joinpath("mon-morceau.mp3").parent.mkdir(parents=True, exist_ok=True) or folder / "mon-morceau.mp3", 2
    )
    (tmp_path / "secret.mp3").write_bytes(b"secret")
    http.put("/api/settings", json={"values": {"assembler": {"music_folder": str(folder)}}})
    mine = [t for t in http.get("/api/music").json() if t.get("personal")]
    assert len(mine) == 1 and mine[0]["id"] == "user:mon-morceau.mp3" and mine[0]["mood"] == "Ma musique"
    assert mine[0]["title"] == "mon-morceau" and mine[0]["artist"] == "" and mine[0]["duration"] > 1
    assert http.get(mine[0]["listen_url"]).status_code == 200
    assert http.get("/api/music/user%3Amon-morceau.mp3/audio").status_code == 200
    for bad in ("user%3A..%2Fsecret.mp3", "user%3A%2Fetc%2Fpasswd", "user%3Ainconnu.mp3"):
        assert http.get(f"/api/music/{bad}/audio").status_code == 404, bad
