"""Publication, accounts, voices and the settings form, from the app."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline import run_state as rs
from video_pipeline.app import accounts, store
from video_pipeline.app.server import AppContext

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

App = tuple[TestClient, AppContext, Path]


def assembled(workdir: Path) -> Path:
    run = full_run(workdir / "output")
    state = rs.RunState.load(run)
    state.mark("assemble", "done", detail="6.0s")
    state.published["youtube"] = rs.Publication(platform="youtube", url="https://youtu.be/x", id="x")
    state.save(run)
    return run


def test_publication_needs_the_explicit_click(app: App) -> None:  # noqa: F811
    http, ctx, workdir = app
    run = assembled(workdir)
    preview = http.get(f"/api/runs/{run.name}/publish").json()
    assert preview["ready"] and preview["video"]["path"] == "final.mp4"
    assert "Illustrations et animations générées par IA." in preview["caption"] and "#h" in preview["caption"]
    platforms = {p["platform"]: p for p in preview["platforms"]}
    assert platforms["youtube"]["published_url"] == "https://youtu.be/x"
    assert any("privé" in w for w in platforms["youtube"]["warnings"])
    assert any("brouillons" in w for w in platforms["tiktok"]["warnings"])
    assert any("non connecté" in w for w in platforms["instagram"]["warnings"])

    refused = http.post(f"/api/runs/{run.name}/publish", json={"platforms": ["tiktok"]})
    assert refused.status_code == 428 and not ctx.jobs.all(), "nothing is started without the click"
    assert http.post(f"/api/runs/{run.name}/publish", json={"platforms": [], "confirmed": True}).status_code == 422
    job = http.post(
        f"/api/runs/{run.name}/publish",
        json={"platforms": ["youtube", "tiktok", "youtube"], "force": True, "confirmed": True},
    ).json()
    assert job["command"] == ["publish", str(run), "--platform", "youtube", "--platform", "tiktok", "--yes", "--force"]


def test_publish_preview_of_a_run_not_assembled(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    preview = http.get(f"/api/runs/{run.name}/publish").json()
    assert not preview["ready"] and preview["blocker"] == "La vidéo n'est pas encore assemblée."


def test_accounts(app: App) -> None:  # noqa: F811
    http, ctx, _ = app
    states = {a["platform"]: a for a in http.get("/api/accounts").json()}
    assert not states["youtube"]["can_connect"] and "fichier client" in states["youtube"]["detail"]

    bad = http.put("/api/accounts/youtube/client", content=b'{"web": {}}')
    assert bad.status_code == 422 and "Application de bureau" in bad.json()["detail"]
    ok = http.put("/api/accounts/youtube/client", content=json.dumps({"installed": {"client_id": "x"}}).encode())
    assert ok.status_code == 200
    client_file = accounts.secrets_dir() / accounts.YOUTUBE_CLIENT
    assert client_file.stat().st_mode & 0o777 == 0o600
    assert next(a for a in ok.json() if a["platform"] == "youtube")["can_connect"]
    assert accounts.secrets_dir().is_relative_to(store.support_dir()), "secrets never in the working folder"

    job = http.post("/api/accounts/youtube/connect").json()
    assert job["command"] == ["auth", "youtube"] and job["label"] == "Connexion YouTube"
    wait(ctx, job["id"])

    http.put("/api/keys/INSTAGRAM_USER_ID", json={"value": "1789"})
    http.put("/api/keys/INSTAGRAM_ACCESS_TOKEN", json={"value": "EAAG-token"})
    instagram = next(a for a in http.get("/api/accounts").json() if a["platform"] == "instagram")
    assert instagram["connected"] and instagram["warning"] is None and "valable jusqu'au" in instagram["detail"]

    (accounts.secrets_dir() / "tiktok_token.json").write_text("{}")
    states = {a["platform"]: a for a in http.delete("/api/accounts/tiktok").json()}
    assert not states["tiktok"]["connected"]


def test_instagram_token_reminder() -> None:
    today = date(2026, 12, 8)
    saved = (datetime(2026, 12, 8) - timedelta(days=55)).isoformat()
    _detail, warning = accounts.instagram_reminder(saved, today)
    assert warning == "Le jeton Instagram expire dans 5 jour(s) : pensez à le renouveler."
    _, expired = accounts.instagram_reminder((datetime(2026, 12, 8) - timedelta(days=61)).isoformat(), today)
    assert expired and "expiré" in expired
    assert accounts.instagram_reminder((datetime(2026, 12, 1)).isoformat(), today)[1] is None
    assert accounts.instagram_reminder(None, today)[1] is not None


def test_voices(app: App, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from video_pipeline import voices

    http, _ctx, workdir = app
    assert http.get("/api/voices").status_code == 409, "the ElevenLabs key is needed"
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    seen: dict[str, Any] = {}

    def fake_search(settings: Any, gender: str, search: str | None, count: int) -> list[dict[str, Any]]:
        seen.update(key=settings.elevenlabs_api_key, gender=gender, search=search, count=count)
        return [
            {
                "voice_id": "v1",
                "public_owner_id": "o1",
                "name": "Henri",
                "accent": "parisian",
                "preview_url": "https://cdn/x.mp3",
                "unknown_field": 1,
            }
        ]

    monkeypatch.setattr(voices, "search_voices", fake_search)
    monkeypatch.setattr(voices, "add_voice", lambda settings, owner, voice: f"added-{voice}")
    found = http.get("/api/voices", params={"gender": "female", "search": "conteur", "count": 5}).json()
    assert found[0]["name"] == "Henri" and "unknown_field" not in found[0]
    assert seen == {"key": "sk_eleven", "gender": "female", "search": "conteur", "count": 5}
    assert "sk_eleven" not in json.dumps(found)
    assert http.post("/api/voices/add", json={"public_owner_id": "o1", "voice_id": "v1"}).json() == {
        "voice_id": "added-v1"
    }

    asked = http.post("/api/voices/test", json={"voice_id": "v1"})
    assert asked.status_code == 409 and asked.json()["plan"]["usd_high"] > 0
    job = http.post("/api/voices/test", json={"voice_id": "v1", "text": "Bonjour", "confirmed": True}).json()
    assert job["command"] == ["voices", "--test", "v1", "--text", "Bonjour"]

    (workdir / "output" / "voix").mkdir(parents=True)
    (workdir / "output" / "voix" / "voix_v1_eleven_v4.mp3").write_bytes(b"ID3audio")
    assert http.get("/api/voices/samples/voix_v1_eleven_v4.mp3").content == b"ID3audio"
    assert http.get("/api/voices/samples/..%2F..%2Fsecret.mp3").status_code == 404

    chosen = http.put("/api/settings/voice", json={"voice_id": "added-v1"}).json()
    assert chosen["values"]["elevenlabs_voice_id"] == "added-v1"
    assert store.load_settings_for_app().elevenlabs_voice_id == "added-v1"


def test_settings_form_and_music(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    form = http.get("/api/settings/form").json()
    assert "properties" in form["json_schema"] and "$defs" in form["json_schema"]
    assert form["labels"]["voice.speed"][0] == "Vitesse" and form["sections"]["pricing"][0] == "Tarifs"
    assert "anthropic_api_key" not in form["values"] and "output_dir" not in form["values"]
    assert "secrets_dir" not in form["values"]["publish"] and form["defaults"]["voice"]["speed"] == 1.0
    assert form["values"]["use_elevenlabs"] is False, "the values stored by the app"

    values = form["values"] | {"voice": form["values"]["voice"] | {"speed": "rapide"}}
    bad = http.put("/api/settings", json={"values": values})
    assert bad.status_code == 422 and bad.json()["detail"] == ["voice.speed : nombre attendu"]

    music = http.put("/api/settings/music", content=b"ID3" + b"\x00" * 50)
    assert (
        music.status_code == 200 and music.json()["values"]["assembler"]["music_path"] == "assets/music/background.mp3"
    )
    assert (workdir / "assets" / "music" / "background.mp3").exists()
    wav = http.put("/api/settings/music", content=b"RIFF\x00\x00\x00\x00WAVEfmt ")
    assert wav.json()["values"]["assembler"]["music_path"] == "assets/music/background.wav"
    assert not (workdir / "assets" / "music" / "background.mp3").exists()
    assert http.put("/api/settings/music", content=b"nope").status_code == 422


def test_worker_secrets_stay_in_application_support(support: Path, keychain: Any, tmp_path: Path) -> None:  # noqa: F811
    from video_pipeline.app.jobs import worker_env
    from video_pipeline.config import Settings, secrets_path

    env = worker_env(tmp_path / "work", keys={})
    assert env["VIDEO_GEN_SECRETS"] == str(store.support_dir() / "secrets")
    import os

    os.environ["VIDEO_GEN_SECRETS"] = env["VIDEO_GEN_SECRETS"]
    try:
        assert (
            secrets_path(Settings(), "secrets/youtube_client_secret.json")
            == accounts.secrets_dir() / accounts.YOUTUBE_CLIENT
        )
    finally:
        del os.environ["VIDEO_GEN_SECRETS"]


def test_clip_settings_show_one_provider_and_one_model_field(app: App) -> None:  # noqa: F811
    """WaveSpeedAI and Sand AI blocks follow the provider; the model is a list with prices; no model_path."""
    http, _, _ = app
    form = http.get("/api/settings/form").json()
    assert "model_path" not in str(form["json_schema"]) and "model_path" not in form["values"]["clips"]["wavespeed"]
    assert form["choices"]["clips.provider"] == {"wavespeed": "WaveSpeedAI", "sandai": "Sand AI"}
    assert form["choices"]["clips.model"]["magi-2"] == "MAGI-2 : 0,0800 $/s"
    assert form["show_when"]["clips.sandai"][0][0] == {"field": "clips.provider", "equals": "sandai", "differs": None}

    values = form["values"] | {"clips": form["values"]["clips"] | {"provider": "sandai"}}
    saved = http.put("/api/settings", json={"values": values})
    assert saved.status_code == 200
    assert http.get("/api/settings/form").json()["values"]["clips"]["provider"] == "sandai"
    unknown = http.put("/api/settings", json={"values": values | {"clips": values["clips"] | {"provider": "other"}}})
    assert unknown.status_code == 422, "an unknown provider is refused, not stored"
