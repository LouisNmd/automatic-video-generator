"""Instrumental music generated with Eleven Music and kept in the music folder (ticket #153). No network."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core.config import Settings
from video_pipeline.engines.sound import music, music_generator
from video_pipeline.workflow import estimates

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401


class ApiError(Exception):
    def __init__(self, status_code: int, body: Any = None) -> None:
        super().__init__(f"status {status_code}")
        self.status_code, self.body = status_code, body


class FakeEleven:
    """Stands for ``elevenlabs.client.ElevenLabs``: remembers every request, answers or fails as told."""

    calls: ClassVar[list[dict[str, Any]]] = []
    plan: ClassVar[list[Any]] = []

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.music = SimpleNamespace(with_raw_response=SimpleNamespace(compose=self._compose))

    @contextmanager
    def _compose(self, **kwargs: Any) -> Iterator[Any]:
        FakeEleven.calls.append(kwargs)
        step = FakeEleven.plan.pop(0) if FakeEleven.plan else b"ID3fake-music"
        if isinstance(step, Exception):
            raise step
        yield SimpleNamespace(data=iter([step[:4], step[4:]]), headers={"song-id": "song_1", "request-id": "r1"})


@pytest.fixture
def eleven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    FakeEleven.calls, FakeEleven.plan = [], []
    monkeypatch.setattr("elevenlabs.client.ElevenLabs", FakeEleven)
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(
        "video_pipeline.engines.sound.music_generator.balances.elevenlabs_tier", lambda *a, **k: "starter"
    )
    settings = Settings()
    settings.elevenlabs_api_key = "sk_test"
    settings.output_dir = tmp_path / "output"
    return settings


def _trial(settings: Settings, name: str = "musique_aaaaaaaa", prompt: str = "Soft strings") -> Path:
    folder = music_generator.samples_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.mp3"
    path.write_bytes(b"ID3some-music")
    path.with_suffix(".json").write_text(json.dumps({"prompt": prompt, "tier": "starter"}), encoding="utf-8")
    return path


# ------------------------------------------------------------------ generating


def test_a_music_is_written_with_its_note_and_one_cost_entry(eleven: Settings, tmp_path: Path) -> None:
    path = music_generator.generate_music(eleven, "  soft strings ", 60)
    assert path.parent == tmp_path / "output" / "musiques" and re.fullmatch(r"musique_[0-9a-f]{8}\.mp3", path.name)
    assert path.read_bytes() == b"ID3fake-music"
    note = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert note["prompt"] == "soft strings" and note["model"] == "music_v2_5" and note["seconds_requested"] == 60
    assert note["tier"] == "starter" and note["song_id"] == "song_1" and note["date"]
    (request,) = FakeEleven.calls
    assert request["prompt"] == "soft strings" and request["music_length_ms"] == 60000
    assert request["force_instrumental"] is True, "no sung words, ever"
    assert request["model_id"] == "music_v2_5" and request["output_format"] == "auto"
    assert request["request_options"] == {"max_retries": 0}, "the SDK must not send a billed call again"
    lines = (tmp_path / "data" / "costs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["service"] == "elevenlabs" and entry["step"] == "music" and entry["source"] == "tarif"
    assert entry["quantity"] == {"seconds": 60.0}, "the length asked for"
    assert entry["usd"] == pytest.approx(0.15)


def test_the_length_is_always_sent_and_the_model_can_be_chosen(eleven: Settings) -> None:
    music_generator.generate_music(eleven, "x", 15, "music_v1")
    assert FakeEleven.calls[0]["music_length_ms"] == 15000 and FakeEleven.calls[0]["model_id"] == "music_v1"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, None, "refuse la clé"),
        (402, None, "offres payantes"),
        (422, {"detail": {"message": "artist name"}}, "sans nom d'artiste ni de chanson (artist name)"),
        (429, {"detail": {"message": "Monthly quota exceeded"}}, "quota mensuel"),
        (429, {"detail": "Too many requests"}, "réessayez dans un moment"),
        (500, None, "code 500"),
    ],
)
def test_a_refusal_is_explained_and_never_sent_again(eleven: Settings, status: int, body: Any, expected: str) -> None:
    FakeEleven.plan = [ApiError(status, body)]
    with pytest.raises(RuntimeError, match=re.escape(expected)):
        music_generator.generate_music(eleven, "x", 60)
    assert len(FakeEleven.calls) == 1, "an answer was received: the billed call is not repeated"
    assert not any(music_generator.samples_dir(eleven).glob("*.mp3")), "nothing is written for a refused call"


def test_a_free_account_is_told_before_any_call(eleven: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("video_pipeline.engines.sound.music_generator.balances.elevenlabs_tier", lambda *a, **k: "free")
    with pytest.raises(RuntimeError, match="offres payantes"):
        music_generator.generate_music(eleven, "x", 60)
    assert FakeEleven.calls == []


def test_a_refused_output_format_is_tried_once_in_a_common_format(eleven: Settings) -> None:
    FakeEleven.plan = [ApiError(422, {"detail": "output_format mp3_48000_192 needs a higher plan"}), b"ID3fake-music"]
    music_generator.generate_music(eleven, "x", 60)
    assert [c["output_format"] for c in FakeEleven.calls] == ["auto", "mp3_44100_128"]
    FakeEleven.calls, FakeEleven.plan = [], [ApiError(422, {"detail": "output_format refused"})] * 2
    with pytest.raises(RuntimeError, match="refusé"):
        music_generator.generate_music(eleven, "x", 60)
    assert len(FakeEleven.calls) == 2, "the fallback is tried once, not again"


def test_only_a_connection_that_could_not_be_made_is_tried_again(eleven: Settings) -> None:
    FakeEleven.plan = [httpx.ConnectError("down"), b"ID3fake-music"]
    music_generator.generate_music(eleven, "x", 60)
    assert len(FakeEleven.calls) == 2
    FakeEleven.calls, FakeEleven.plan = [], [httpx.ConnectError("down"), httpx.ConnectError("down")]
    with pytest.raises(RuntimeError, match="inaccessible"):
        music_generator.generate_music(eleven, "x", 60)
    assert len(FakeEleven.calls) == 2, "two tries, never more"


def test_bad_requests_and_a_missing_key_are_refused_before_any_call(eleven: Settings) -> None:
    for seconds, prompt, model in ((14, "x", None), (91, "x", None), (60, " ", None), (60, "x", "music_v9")):
        with pytest.raises(ValueError):
            music_generator.generate_music(eleven, prompt, seconds, model)
    eleven.elevenlabs_api_key = ""
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        music_generator.generate_music(eleven, "x", 60)
    assert FakeEleven.calls == []


def test_the_estimate_is_the_seconds_asked_at_the_posted_price() -> None:
    settings = Settings()
    assert estimates.estimate_music(settings, 60).usd_high == pytest.approx(0.15)
    assert settings.pricing.elevenlabs_music_price_date == "2026-12-11"
    assert settings.pricing.elevenlabs_music_price_source.startswith("https://elevenlabs.io/pricing")
    assert settings.music.model == "music_v2_5" and settings.music.default_seconds == 60


def test_every_mood_has_an_instrumental_prompt_without_artist_names() -> None:
    assert tuple(music_generator.PROMPTS) == music.MOODS
    for prompt in music_generator.PROMPTS.values():
        assert "instrumental" in prompt and "no vocals" in prompt and "voice-over" in prompt


# ------------------------------------------------------------------ keeping and removing


def test_keeping_copies_as_it_is_into_the_music_folder_and_the_montage_can_choose_it(
    eleven: Settings, tmp_path: Path
) -> None:
    folder = tmp_path / "mes-musiques"
    eleven.assembler.music_folder = str(folder)
    sample = _trial(eleven)
    kept = music_generator.keep_music(eleven, sample.name, "Mystère 2026-12-12")
    assert kept == folder / "Mystère 2026-12-12.mp3" and kept.read_bytes() == sample.read_bytes()
    note = json.loads(kept.with_suffix(".json").read_text(encoding="utf-8"))
    assert note["prompt"] == "Soft strings" and note["kept"] and note["title"] == "Mystère 2026-12-12"
    assert music.resolve_music(eleven, "user:Mystère 2026-12-12.mp3").path == kept
    assert [t.name for t in music.list_user_music(eleven)[0]] == [kept.name], "the note is not a music"
    again = music_generator.keep_music(eleven, sample.name, "Mystère 2026-12-12")
    assert again.name == "Mystère 2026-12-12 2.mp3" and kept.exists(), "never over a file"


def test_a_title_is_a_clean_file_name(eleven: Settings, tmp_path: Path) -> None:
    eleven.assembler.music_folder = str(tmp_path / "m")
    sample = _trial(eleven)
    assert music_generator.keep_music(eleven, sample.name, "../../etc/.passwd: *?").parent == tmp_path / "m"
    assert music_generator.clean_title("  ..Épique/ & Cie!  ") == "Épique Cie"
    assert music_generator.clean_title("///") == "Musique"


def test_without_a_folder_the_caller_gives_one_or_it_is_an_error(eleven: Settings, tmp_path: Path) -> None:
    sample = _trial(eleven)
    with pytest.raises(ValueError, match="dossier de musiques"):
        music_generator.keep_music(eleven, sample.name, "x")
    created = music_generator.keep_music(eleven, sample.name, "x", music_generator.default_folder())
    assert created.parent == tmp_path / "data" / "assets" / "musiques" and created.is_file()


def test_a_trial_name_with_a_path_is_refused(eleven: Settings, tmp_path: Path) -> None:
    eleven.assembler.music_folder = str(tmp_path / "m")
    _trial(eleven)
    (eleven.output_dir / "secret.mp3").write_bytes(b"x")
    for bad in ("../secret.mp3", "/etc/passwd", "a/b.mp3", "musique.json", "absent.mp3"):
        with pytest.raises(FileNotFoundError):
            music_generator.keep_music(eleven, bad, "x")


def test_removing_moves_the_music_and_its_note_and_deletes_nothing(eleven: Settings, tmp_path: Path) -> None:
    eleven.assembler.music_folder = str(tmp_path / "m")
    kept = music_generator.keep_music(eleven, _trial(eleven).name, "Tension")
    (tmp_path / "m" / "Ma propre musique.mp3").write_bytes(b"ID3mine")
    assert [k.name for k in music_generator.list_kept(eleven)] == ["Tension.mp3"], "only what the app generated"
    moved = music_generator.remove_music(eleven, kept.name)
    assert moved == tmp_path / "m" / "_retirées" / "Tension.mp3" and moved.is_file()
    assert moved.with_suffix(".json").is_file() and not kept.exists() and not kept.with_suffix(".json").exists()
    assert [t.name for t in music.list_user_music(eleven)[0]] == ["Ma propre musique.mp3"], "_retirées is ignored"
    for bad in ("../x.mp3", "/etc/passwd", "absent.mp3", "Ma propre musique.mp3"):
        with pytest.raises(FileNotFoundError):
            music_generator.remove_music(eleven, bad)
    assert (tmp_path / "m" / "Ma propre musique.mp3").exists(), "a file the app did not generate is never moved"
    again = music_generator.keep_music(eleven, _trial(eleven).name, "Tension")
    assert music_generator.remove_music(eleven, again.name).name == "Tension 2.mp3"


def test_generated_music_has_no_effect_on_a_cache_key() -> None:
    from video_pipeline.core.assembly_options import (
        AssemblyOptions,  # noqa: F401  (imported: the montage fingerprint is unchanged)
    )

    first, second = Settings(), Settings()
    second.music.model, second.music.default_seconds = "music_v1", 30
    second.pricing.elevenlabs_music_per_minute = 9.0
    assert first.assembler == second.assembler and first.voice == second.voice and first.clips == second.clips


# ------------------------------------------------------------------ the app

App = tuple[TestClient, AppContext, Path]


def test_generating_asks_for_confirmation_then_starts_the_worker(app: App) -> None:  # noqa: F811
    http, ctx, _ = app
    # An untouched suggestion: its English is sent, without any translation (#466).
    body = {"prompt": music_generator.PROMPTS_FR["Mystère"], "seconds": 60}
    assert http.post("/api/music/generated/generate", json=body).status_code == 409, "the key is needed"
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    asked = http.post("/api/music/generated/generate", json=body)
    assert asked.status_code == 409
    plan = asked.json()["plan"]
    assert plan["usd_high"] == pytest.approx(0.15) and plan["items"][0]["step"] == "music"
    job = http.post("/api/music/generated/generate", json={**body, "confirmed": True}).json()
    assert job["command"] == ["music", "--generate", music_generator.PROMPTS["Mystère"], "--seconds", "60", "--yes"]
    assert "sk_eleven" not in json.dumps(job)
    wait(ctx, job["id"])  # one generation at a time: the next one starts when this one is over
    model = http.post("/api/music/generated/generate", json={**body, "model": "music_v1", "confirmed": True}).json()
    assert model["command"][-2:] == ["--model", "music_v1"]


def test_generating_checks_the_limits(app: App) -> None:  # noqa: F811
    http, _, _ = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    for seconds in (14, 91):
        assert http.post("/api/music/generated/generate", json={"prompt": "x", "seconds": seconds}).status_code == 422
    assert http.post("/api/music/generated/generate", json={"prompt": " ", "seconds": 60}).status_code == 422
    bad = {"prompt": "x", "seconds": 60, "model": "music_v9"}
    assert http.post("/api/music/generated/generate", json=bad).status_code == 422


def test_two_generations_at_the_same_time_are_refused(app: App, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    http, ctx, _ = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    with monkeypatch.context() as patch:
        patch.setattr(ctx.jobs, "running", lambda: [SimpleNamespace(id="j", command=["music", "--generate", "x"])])
        refused = http.post("/api/music/generated/generate", json={"prompt": "x", "seconds": 60, "confirmed": True})
    assert refused.status_code == 409 and "déjà en cours" in refused.json()["detail"]


def test_trials_are_served_only_from_their_folder(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    folder = workdir / "output" / "musiques"
    folder.mkdir(parents=True)
    (folder / "musique_aaaaaaaa.mp3").write_bytes(b"ID3audio")
    (workdir / "output" / "secret.mp3").write_bytes(b"secret")
    assert http.get("/api/music/generated/samples/musique_aaaaaaaa.mp3").content == b"ID3audio"
    for bad in ("..%2Fsecret.mp3", "%2Fetc%2Fpasswd", "absent.mp3", "musique_aaaaaaaa.json"):
        assert http.get(f"/api/music/generated/samples/{bad}").status_code == 404, bad
    kept = http.post("/api/music/generated/keep", json={"sample": "../secret.mp3", "title": "x"})
    assert kept.status_code == 404
    assert http.get("/api/settings").json()["values"].get("assembler", {}).get("music_folder", "") == ""


def test_keeping_without_a_folder_creates_it_writes_the_setting_and_the_montage_lists_it(
    app: App,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    monkeypatch.setattr("video_pipeline.connectors.balances.elevenlabs_tier", lambda *a, **k: "starter")
    library = http.get("/api/music/generated").json()
    assert library["folder"] == "" and library["create_folder"].endswith("assets/musiques")
    assert set(library["prompts"]) == set(music.MOODS) and library["default_seconds"] == 60
    assert library["licence"].startswith("Instrumental.") and library["unavailable"] == ""
    folder = workdir / "output" / "musiques"
    folder.mkdir(parents=True)
    (folder / "musique_bbbbbbbb.mp3").write_bytes(b"ID3audio")
    (folder / "musique_bbbbbbbb.json").write_text(json.dumps({"prompt": "p"}), encoding="utf-8")
    kept = http.post(
        "/api/music/generated/keep", json={"sample": "musique_bbbbbbbb.mp3", "title": "Mystère 2026-12-12"}
    )
    assert kept.status_code == 200, kept.text
    after = kept.json()
    assert after["folder"].endswith("assets/musiques") and after["create_folder"] == ""
    (item,) = after["musics"]
    assert item["id"] == "user:Mystère 2026-12-12.mp3" and item["prompt"] == "p"
    assert http.get("/api/settings").json()["values"]["assembler"]["music_folder"] == after["folder"]
    montage = {m["id"] for m in http.get("/api/music").json()}
    assert "user:Mystère 2026-12-12.mp3" in montage, "choosable at the Montage (#150)"
    assert http.get(item["listen_url"]).status_code == 200
    removed = http.post("/api/music/generated/remove", json={"name": item["name"]}).json()
    assert removed["musics"] == []
    assert http.post("/api/music/generated/remove", json={"name": "../x.mp3"}).status_code == 404
    assert (Path(after["folder"]) / "_retirées" / item["name"]).is_file()


def test_a_free_account_sees_why_it_cannot_generate(app: App, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    http, _, _ = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    monkeypatch.setattr("video_pipeline.connectors.balances.elevenlabs_tier", lambda *a, **k: "free")
    library = http.get("/api/music/generated").json()
    assert library["tier"] == "free" and "offres payantes" in library["unavailable"]


def test_the_library_without_a_key_has_no_error(app: App) -> None:  # noqa: F811
    http, _, _ = app
    library = http.get("/api/music/generated").json()
    assert library["tier"] == "" and library["unavailable"] == "" and library["musics"] == []


def test_the_cli_asks_for_confirmation(eleven: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    from video_pipeline.app.cli import build_parser, run_command

    args = build_parser().parse_args(["music", "--generate", "soft strings"])
    with pytest.raises(ValueError, match="--yes"):
        run_command(args, eleven)
    assert FakeEleven.calls == []
    args = build_parser().parse_args(["music", "--generate", "soft strings", "--seconds", "30", "--yes"])
    result = run_command(args, eleven)
    assert result["sample"].startswith("musique_") and FakeEleven.calls[0]["music_length_ms"] == 30000
    assert "$" in capsys.readouterr().out, "the cost is shown before the call"
