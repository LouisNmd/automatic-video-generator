"""The CC0 music catalogue and the choice of a music per video (ticket #94). No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.connectors.ffmpeg import probe_duration
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings, resource_path
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.publishing.base import PostContent
from video_pipeline.engines.sound import music as music_module
from video_pipeline.engines.sound.music import MINE, NONE, credit_line, load_catalog, resolve_music
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.validation import stage_states

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .render_video import render_video
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run
from .test_validation import pipe  # noqa: F401


def _entry(track_id: str, mood: str = "Mystère", **extra: object) -> dict[str, object]:
    return {
        "id": track_id,
        "title": f"Titre {track_id}",
        "artist": "Artiste",
        "mood": mood,
        "duration": 12.0,
        "file": f"{track_id}.mp3",
        "vocals": False,
        **extra,
    }


@pytest.fixture
def shipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake « shipped » folder with two tracks, one entry whose file is missing and one unreadable entry."""
    root = tmp_path / "resources"
    folder = root / "assets" / "music"
    folder.mkdir(parents=True)
    for name in ("brume", "orage"):
        (folder / f"{name}.mp3").write_bytes(b"x")
    catalog = [_entry("brume"), _entry("orage", "Tension", start_seconds=2.5), _entry("fantome"), {"id": "casse"}]
    (folder / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    real = music_module.resource_path
    monkeypatch.setattr(
        music_module, "resource_path", lambda rel: root / rel if rel.startswith("assets/music") else real(rel)
    )
    return root


def _settings(tmp_path: Path, **assembler: object) -> Settings:
    settings = Settings()
    settings.assembler.music_path = str(tmp_path / "ma-musique.mp3")
    for key, value in assembler.items():
        setattr(settings.assembler, key, value)
    return settings


# ------------------------------------------------------------------ the shipped catalogue


def test_the_shipped_catalogue_is_consistent() -> None:
    """Every listed file exists, every file of assets/music is listed, everything is CC0 (empty is valid)."""
    folder = resource_path("assets/music")
    raw = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    ids = [entry["id"] for entry in raw]
    assert len(ids) == len(set(ids))
    for entry in raw:
        assert entry["license"].startswith("CC0"), f"{entry['id']} : seule la licence CC0 est acceptée"
        assert (folder / entry["file"]).is_file()
        assert entry["mood"] in music_module.MOODS
        assert entry["vocals"] is False, f"{entry['id']} : musique instrumentale uniquement (#107)"
        assert entry["url"].startswith("https://") and entry["downloaded"]
    listed = {entry["file"] for entry in raw}
    audio = {p.name for p in folder.iterdir() if p.suffix.lower() in {".mp3", ".m4a", ".aac", ".ogg", ".wav"}}
    assert audio == listed, "un fichier audio n'est pas dans catalog.json (ou l'inverse)"
    assert len(load_catalog()) == len(raw)
    assert sum((folder / f).stat().st_size for f in listed) < 20 * 1024 * 1024


def test_the_catalogue_leaves_out_what_is_unusable(shipped: Path) -> None:
    assert [t.id for t in load_catalog()] == ["brume", "orage"]


def test_a_track_with_vocals_is_left_out_with_a_warning(shipped: Path) -> None:
    from loguru import logger

    folder = shipped / "assets" / "music"
    (folder / "chanson.mp3").write_bytes(b"x")
    (folder / "sans-champ.mp3").write_bytes(b"x")
    no_field = _entry("sans-champ")
    del no_field["vocals"]
    catalog = [_entry("brume"), _entry("chanson", vocals=True), no_field]
    (folder / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="WARNING")
    try:
        assert [t.id for t in load_catalog()] == ["brume"]
    finally:
        logger.remove(sink)
    text = " ".join(messages)
    assert "chanson" in text and "paroles" in text, "the sung track is reported in French"
    assert "illisible" in text, "an entry without the required `vocals` field is refused too"


def test_a_missing_or_broken_catalogue_is_an_empty_list(shipped: Path) -> None:
    (shipped / "assets/music/catalog.json").write_text("{pas du json", encoding="utf-8")
    assert load_catalog() == []
    (shipped / "assets/music/catalog.json").unlink()
    assert load_catalog() == []


# ------------------------------------------------------------------ resolving the choice


def test_no_choice_means_the_default_music(shipped: Path, tmp_path: Path) -> None:
    assert resolve_music(_settings(tmp_path), None).path is None
    assert resolve_music(_settings(tmp_path, music_default="brume"), None).id == "brume"
    assert resolve_music(_settings(tmp_path, music_default="none"), None).path is None


def test_without_default_the_users_own_file_still_plays(shipped: Path, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    (tmp_path / "ma-musique.mp3").write_bytes(b"x")
    chosen = resolve_music(settings, None)
    assert chosen.id == MINE and chosen.path == tmp_path / "ma-musique.mp3"
    assert resolve_music(settings, "none").path is None


@pytest.mark.parametrize("value", ["none", "", "  "])
def test_none_and_empty_mean_no_music(shipped: Path, tmp_path: Path, value: str) -> None:
    chosen = resolve_music(_settings(tmp_path, music_default="brume"), value)
    assert chosen.id == NONE and chosen.path is None and chosen.warning is None


def test_a_track_is_chosen_by_id_with_its_start(shipped: Path, tmp_path: Path) -> None:
    chosen = resolve_music(_settings(tmp_path), "orage")
    assert chosen.path == shipped / "assets/music/orage.mp3" and chosen.start == 2.5 and chosen.warning is None


def test_an_unknown_track_gives_the_default_and_a_warning_never_an_error(shipped: Path, tmp_path: Path) -> None:
    chosen = resolve_music(_settings(tmp_path, music_default="brume"), "disparue")
    assert chosen.id == "brume" and chosen.warning and "« disparue » n'existe plus" in chosen.warning
    assert resolve_music(_settings(tmp_path), MINE).warning, "« mine » without a file is unknown too"


def test_the_credit_line_is_short_and_not_for_the_users_own_music(shipped: Path, tmp_path: Path) -> None:
    assert credit_line(resolve_music(_settings(tmp_path), "brume")) == "Musique : Titre brume – Artiste (CC0)"
    assert credit_line(resolve_music(_settings(tmp_path), "none")) is None
    (tmp_path / "ma-musique.mp3").write_bytes(b"x")
    assert credit_line(resolve_music(_settings(tmp_path), MINE)) is None


# ------------------------------------------------------------------ the options and the mixing


def test_the_music_choice_is_part_of_the_assembly_options(tmp_path: Path) -> None:
    assert AssemblyOptions().music is None
    AssemblyOptions(music="brume").save(tmp_path)
    assert AssemblyOptions.load(tmp_path).music == "brume"
    (tmp_path / "assembly.json").write_text('{"flash_scenes": [1]}', encoding="utf-8")
    assert AssemblyOptions.load(tmp_path).music is None, "an older file has no music: the default one"


def _command(tmp_path: Path, music: Path | None, start: float = 0.0) -> list[str]:
    return Assembler(Settings()).build_mux_command(
        tmp_path / "video.mp4", tmp_path / "voice.mp3", tmp_path / "o.mp4", 10.0, music, start
    )


def test_no_music_means_no_music_input_in_the_command(tmp_path: Path) -> None:
    cmd = _command(tmp_path, None)
    assert "-stream_loop" not in cmd and "sidechaincompress" not in cmd[cmd.index("-filter_complex") + 1]


def test_the_music_has_fades_a_start_and_loops(tmp_path: Path) -> None:
    music = tmp_path / "m.mp3"
    music.write_bytes(b"x")
    cmd = _command(tmp_path, music, start=3.0)
    assert cmd[cmd.index("-stream_loop") + 1 : cmd.index("-stream_loop") + 6] == [
        "-1",
        "-ss",
        "3.000",
        "-i",
        str(music),
    ]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "afade=t=in:st=0:d=0.5" in graph
    assert "afade=t=out:st=8.500:d=1.5" in graph


# ------------------------------------------------------------------ the pipeline


@pytest.mark.slow
@requires_ffmpeg
def test_music_never_changes_the_duration(tmp_path: Path) -> None:
    image = make_color_image(tmp_path / "a.png", "red")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    music = make_tone(tmp_path / "m.mp3", 1.5)  # shorter than the video: looped
    captions = tmp_path / "c.ass"
    captions.write_text(Path("examples/captions_example.ass").read_text(encoding="utf-8"), encoding="utf-8")
    settings = Settings()
    settings.assembler.ken_burns = False
    plain = render_video(settings, [image], [4.0], voice, captions, tmp_path / "plain.mp4")
    with_music = render_video(
        settings, [image], [4.0], voice, captions, tmp_path / "music.mp4", music=music, music_start=0.5
    )
    assert probe_duration(with_music) == pytest.approx(probe_duration(plain), abs=0.1)


@pytest.mark.slow
def test_the_choice_is_part_of_the_montage_stage(pipe: tuple[Pipeline, dict[str, list]], shipped: Path) -> None:  # noqa: F811
    from video_pipeline.workflow.fingerprints import _edit_choices

    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    before = _edit_choices(run_dir, pipeline.settings)
    assert _edit_choices(run_dir, pipeline.settings) == before
    AssemblyOptions(music="brume").save(run_dir)
    chosen = _edit_choices(run_dir, pipeline.settings)
    assert chosen != before
    AssemblyOptions(music="brume", flash_scenes=[]).save(run_dir)
    assert _edit_choices(run_dir, pipeline.settings) == chosen, "the same choice changes nothing"
    assert stage_states(run_dir, pipeline.settings)


def test_the_credit_line_goes_in_credits_and_caption_only_when_asked(
    pipe: tuple[Pipeline, dict[str, list]],  # noqa: F811
    shipped: Path,
) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    music = resolve_music(pipeline.settings, "brume")
    pipeline._write_music_credit(run_dir, music)
    assert "Musique" not in (run_dir / "credits.txt").read_text(encoding="utf-8")
    pipeline.settings.assembler.music_credit = True
    pipeline._write_music_credit(run_dir, music)
    pipeline._write_music_credit(run_dir, music)
    text = (run_dir / "credits.txt").read_text(encoding="utf-8")
    assert text.count("Musique : Titre brume – Artiste (CC0)") == 1
    pipeline._write_music_credit(run_dir, resolve_music(pipeline.settings, "none"))
    assert "Musique" not in (run_dir / "credits.txt").read_text(encoding="utf-8")
    pipeline._write_music_credit(run_dir, music)
    post = PostContent(
        video_path=run_dir / "final.mp4",
        title="t",
        description="d",
        hashtags=[],
        credits=["Musique : Titre brume – Artiste (CC0)"],
    )
    assert post.caption.endswith("Musique : Titre brume – Artiste (CC0)") and "Images :" not in post.caption


@pytest.mark.slow
def test_the_cli_choice_is_saved_before_assembling(pipe: tuple[Pipeline, dict[str, list]], shipped: Path) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    make_tone(shipped / "assets/music/brume.mp3", 2)
    pipeline.settings.assembler.music_default = "orage"
    pipeline.assemble(run_dir, music="brume")
    assert AssemblyOptions.load(run_dir).music == "brume"
    pipeline.assemble(run_dir, music="")
    assert AssemblyOptions.load(run_dir).music == "none"


# ------------------------------------------------------------------ the API


def test_the_list_has_the_tracks_without_paths(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,
) -> None:
    http, _, _ = app
    tracks = http.get("/api/music").json()
    assert [t["id"] for t in tracks] == ["brume", "orage"]
    assert tracks[0]["listen_url"] == "/api/music/brume/audio" and tracks[1]["mood"] == "Tension"
    assert str(shipped) not in json.dumps(tracks)


def test_an_empty_catalogue_is_an_empty_list(app: tuple[TestClient, AppContext, Path], shipped: Path) -> None:  # noqa: F811
    (shipped / "assets/music/catalog.json").write_text("[]", encoding="utf-8")
    http, _, _ = app
    assert http.get("/api/music").json() == []


def test_the_audio_is_served_with_range_and_only_for_known_tracks(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,
) -> None:
    http, _, _ = app
    (shipped / "assets/music/brume.mp3").write_bytes(b"0123456789")
    full = http.get("/api/music/brume/audio")
    assert full.status_code == 200 and full.content == b"0123456789"
    part = http.get("/api/music/brume/audio", headers={"Range": "bytes=2-4"})
    assert part.status_code == 206 and part.content == b"234"
    assert http.get("/api/music/..%2F..%2Fsettings/audio").status_code == 404
    assert http.get("/api/music/inconnue/audio").status_code == 404
    assert http.get("/api/music/fantome/audio").status_code == 404, "listed but file missing"
    assert http.get(f"/api/music/{MINE}/audio").status_code == 404, "no file of the user"


def test_music_needs_the_token(app: tuple[TestClient, AppContext, Path], shipped: Path) -> None:  # noqa: F811
    http, _, _ = app
    anonymous = TestClient(http.app, base_url="http://127.0.0.1:8765")
    assert anonymous.get("/api/music").status_code in (401, 403)
    assert anonymous.get("/api/music/brume/audio").status_code in (401, 403)


def test_the_users_own_music_is_listed_when_the_file_exists(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,
) -> None:
    http, _, workdir = app
    make_tone(workdir / "ma.mp3", 2)
    http.put("/api/settings", json={"values": {"assembler": {"music_path": str(workdir / "ma.mp3")}}})
    mine = [t for t in http.get("/api/music").json() if t["id"] == MINE]
    assert mine and mine[0]["title"] == "Ma musique" and mine[0]["mood"] == "Ma musique"
    assert http.get(f"/api/music/{MINE}/audio").status_code == 200


def test_the_choice_is_saved_with_the_assembly_and_kept_when_not_mentioned(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    saved = http.put(url, json={"flash_scenes": [], "music": "orage"})
    assert saved.status_code == 200 and saved.json()["music"] == "orage"
    assert AssemblyOptions.load(run).music == "orage"
    assert http.put(url, json={"flash_scenes": [0]}).json()["music"] == "orage"
    assert http.put(url, json={"flash_scenes": [], "music": None}).json()["music"] is None
    assert http.put(url, json={"flash_scenes": [], "music": "none"}).json()["music"] == "none"
    assert http.get(url).json()["music_default"] == "none"


def test_the_choice_waits_for_a_task_on_the_video(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    shipped: Path,
) -> None:
    from video_pipeline.core.run_lock import run_lock

    http, _, workdir = app
    run = full_run(workdir / "output")
    with run_lock(run, "other"):
        assert http.put(f"/api/runs/{run.name}/assembly", json={"music": "orage"}).status_code == 409
    assert not (run / "assembly.json").exists()


def test_the_settings_form_labels_the_new_settings(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, _ = app
    form = json.dumps(http.get("/api/settings/form").json(), ensure_ascii=False)
    for label in ("Musique par défaut", "Fondu d'entrée de la musique", "Citer la musique dans la légende"):
        assert label in form


# ------------------------------------------------------------------ the preparation script


@pytest.mark.slow
@requires_ffmpeg
def test_prepare_music_builds_catalogue_and_licences_from_verified_tracks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_music", Path("scripts/prepare_music.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    folder = tmp_path / "music"
    (folder / "_originaux").mkdir(parents=True)
    make_tone(folder / "_originaux" / "a.mp3", 8)
    make_tone(folder / "_originaux" / "b.mp3", 8)
    plan = [
        {"id": "ok", "title": "Ok", "artist": "A", "mood": "Mystère", "url": "https://x.test/ok", "original": "a.mp3",
         "max_seconds": 5, "license": "CC0-1.0", "license_verified": True, "vocals_verified": True},
        {"id": "pas-verifie", "title": "Non", "artist": "A", "mood": "Tension", "url": "https://x.test/non",
         "original": "b.mp3", "license": "CC0-1.0", "license_verified": False},
    ]  # fmt: skip
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "catalog.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(module, "MUSIC", folder)
    monkeypatch.setattr(module, "ORIGINALS", folder / "_originaux")
    monkeypatch.setattr("sys.argv", ["prepare_music.py"])
    assert module.main() == 0
    catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in catalog] == ["ok"] and catalog[0]["license"] == "CC0-1.0"
    assert probe_duration(folder / "ok.mp3") == pytest.approx(5.0, abs=0.3)
    assert not (folder / "pas-verifie.mp3").exists()
    assert "https://x.test/ok" in (folder / "LICENSES.md").read_text(encoding="utf-8")


@pytest.mark.slow
@requires_ffmpeg
def test_prepare_music_needs_the_no_vocals_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_music", Path("scripts/prepare_music.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    folder = tmp_path / "music"
    (folder / "_originaux").mkdir(parents=True)
    make_tone(folder / "_originaux" / "a.mp3", 8)
    make_tone(folder / "_originaux" / "b.mp3", 8)
    base = {"title": "T", "artist": "A", "mood": "Mystère", "url": "https://x.test/t", "license": "CC0-1.0"}
    plan = [
        {**base, "id": "instru", "original": "a.mp3", "max_seconds": 5,
         "license_verified": True, "vocals_verified": True},
        {**base, "id": "pas-ecoute", "original": "b.mp3", "max_seconds": 5, "license_verified": True},
    ]  # fmt: skip
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "catalog.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(module, "MUSIC", folder)
    monkeypatch.setattr(module, "ORIGINALS", folder / "_originaux")
    monkeypatch.setattr("sys.argv", ["prepare_music.py"])
    assert module.main() == 0
    catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in catalog] == ["instru"] and catalog[0]["vocals"] is False


def test_the_plan_marks_every_track_as_to_listen_to() -> None:
    plan = json.loads(resource_path("assets/music/plan.json").read_text(encoding="utf-8"))
    assert plan and all("vocals_verified" in entry for entry in plan)
