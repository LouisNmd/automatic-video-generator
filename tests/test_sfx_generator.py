"""Sound effects generated with ElevenLabs and kept in the shared folder (ticket #152). No network."""

from __future__ import annotations

import json
import re
import subprocess
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient

from video_pipeline import costs, sfx_audio, sfx_generator
from video_pipeline.app.server import AppContext
from video_pipeline.config import Settings
from video_pipeline.effects import sfx_variants

from .conftest import requires_ffmpeg
from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_sfx_bank import _wav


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
        self.text_to_sound_effects = SimpleNamespace(with_raw_response=SimpleNamespace(convert=self._convert))

    @contextmanager
    def _convert(self, **kwargs: Any) -> Iterator[Any]:
        FakeEleven.calls.append(kwargs)
        step = FakeEleven.plan.pop(0) if FakeEleven.plan else b"ID3fake-audio"
        if isinstance(step, Exception):
            raise step
        yield SimpleNamespace(data=iter([step[:4], step[4:]]), headers={"character-cost": "40", "request-id": "r1"})


@pytest.fixture
def eleven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    FakeEleven.calls, FakeEleven.plan = [], []
    monkeypatch.setattr("elevenlabs.client.ElevenLabs", FakeEleven)
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    monkeypatch.setattr("video_pipeline.sfx_generator.balances.elevenlabs_tier", lambda *a, **k: "starter")
    monkeypatch.setattr(sfx_generator, "sfx_audio_seconds", lambda path: 0.9)
    settings = Settings()
    settings.elevenlabs_api_key = "sk_test"
    settings.output_dir = tmp_path / "output"
    return settings


# ------------------------------------------------------------------ generating


def test_a_sound_is_written_with_its_note_and_one_cost_entry(eleven: Settings, tmp_path: Path) -> None:
    path = sfx_generator.generate_sfx(eleven, "  a soft whoosh ", 0.8, "whoosh")
    assert path.parent == tmp_path / "output" / "sons" and re.fullmatch(r"sfx_whoosh_[0-9a-f]{8}\.mp3", path.name)
    assert path.read_bytes() == b"ID3fake-audio"
    note = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert note["prompt"] == "a soft whoosh" and note["model"] == "eleven_text_to_sound_v3"
    assert note["duration_requested"] == 0.8 and note["tier"] == "starter" and note["date"]
    (request,) = FakeEleven.calls
    assert request["text"] == "a soft whoosh" and request["duration_seconds"] == 0.8
    assert request["model_id"] == "eleven_text_to_sound_v3" and request["output_format"] == "mp3_44100_128"
    assert request["request_options"] == {"max_retries": 0}, "the SDK must not send a billed call again"
    entries = [
        json.loads(line) for line in (tmp_path / "data" / "costs.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["service"] == "elevenlabs" and entry["step"] == "sfx" and entry["source"] == "tarif"
    assert entry["quantity"] == {"seconds": 0.9, "characters": 40.0}
    assert entry["usd"] == pytest.approx(0.9 * 0.12 / 60)


def test_the_model_can_be_chosen_and_another_variant_is_another_file(eleven: Settings) -> None:
    FakeEleven.plan = [b"ID3one-sound", b"ID3two-sounds"]
    first = sfx_generator.generate_sfx(eleven, "a hit", 1.0, "impact", "eleven_text_to_sound_v2")
    second = sfx_generator.generate_sfx(eleven, "a hit", 1.0, "impact")
    assert first != second and first.exists() and second.exists()
    assert [c["model_id"] for c in FakeEleven.calls] == ["eleven_text_to_sound_v2", "eleven_text_to_sound_v3"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "refuse la clé"),
        (422, "reformulez-la (Prompt too violent)"),
        (429, "réessayez dans un moment"),
        (500, "code 500"),
    ],
)
def test_a_refusal_is_explained_and_never_sent_again(eleven: Settings, status: int, expected: str) -> None:
    FakeEleven.plan = [ApiError(status, {"detail": {"message": "Prompt too violent"}})]
    with pytest.raises(RuntimeError, match=re.escape(expected)):
        sfx_generator.generate_sfx(eleven, "x", 1.0, "impact")
    assert len(FakeEleven.calls) == 1, "an answer was received: the billed call is not repeated"


def test_only_a_connection_that_could_not_be_made_is_tried_again(
    eleven: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    FakeEleven.plan = [httpx.ConnectError("down"), b"ID3fake-audio"]
    sfx_generator.generate_sfx(eleven, "x", 1.0, "whoosh")
    assert len(FakeEleven.calls) == 2
    FakeEleven.calls, FakeEleven.plan = [], [httpx.ConnectError("down"), httpx.ConnectError("down")]
    with pytest.raises(RuntimeError, match="inaccessible"):
        sfx_generator.generate_sfx(eleven, "x", 1.0, "whoosh")
    assert len(FakeEleven.calls) == 2, "two tries, never more"


def test_a_missing_key_and_bad_requests_are_refused_before_any_call(eleven: Settings) -> None:
    for kind, seconds, prompt in (
        ("music", 1.0, "x"),
        ("whoosh", 0.2, "x"),
        ("whoosh", 11.0, "x"),
        ("whoosh", 1.0, " "),
    ):
        with pytest.raises(ValueError):
            sfx_generator.generate_sfx(eleven, prompt, seconds, kind)
    eleven.elevenlabs_api_key = ""
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        sfx_generator.generate_sfx(eleven, "x", 1.0, "whoosh")
    assert FakeEleven.calls == []


def test_an_unreadable_tier_means_no_tier_never_an_error(eleven: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline import balances

    monkeypatch.undo()  # the real function, with a session that fails
    FakeEleven.calls, FakeEleven.plan = [], []

    class Down:
        def get(self, *a: Any, **k: Any) -> Any:
            import requests

            raise requests.ConnectionError("down")

    assert balances.elevenlabs_tier(Down(), "key") == ""  # type: ignore[arg-type]
    assert balances.elevenlabs_tier(Down(), "") == ""  # type: ignore[arg-type]


# ------------------------------------------------------------------ the cost estimate


def test_the_estimate_is_the_seconds_at_the_posted_price() -> None:
    settings = Settings()
    estimate = costs.estimate_sfx(settings, 3.0)
    assert estimate.usd_high == pytest.approx(0.006) and "0,12" not in estimate.detail
    assert settings.pricing.elevenlabs_sfx_price_date == "2026-12-11"
    assert settings.pricing.elevenlabs_sfx_price_source.startswith("https://elevenlabs.io/pricing")


# ------------------------------------------------------------------ keeping and removing


def _sample(settings: Settings, name: str = "sfx_whoosh_aaaaaaaa", lead: float = 0.5, tail: float = 0.5) -> Path:
    """An MP3 trial: 0.4 s of tone between two silences."""
    folder = sfx_generator.samples_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=0.4", "-af",
         f"adelay={int(lead * 1000)},apad=pad_dur={tail}", str(path)],
        check=True,
    )  # fmt: skip
    path.with_suffix(".json").write_text(
        json.dumps({"prompt": "Un whoosh très doux !", "tier": "starter"}), encoding="utf-8"
    )
    return path


def _seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


@pytest.fixture
def shipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The app's own sounds: a whoosh and an impact."""
    root = tmp_path / "app"
    _wav(root / "assets/sfx/whoosh/app.wav", 0.4)
    _wav(root / "assets/sfx/impact/app.wav", 0.4)
    monkeypatch.setattr("video_pipeline.effects.resource_path", lambda rel: root / rel)
    return root


@requires_ffmpeg
def test_keeping_cuts_the_silence_levels_and_replaces_the_app_sounds_for_that_type_only(
    eleven: Settings, shipped: Path, tmp_path: Path
) -> None:
    sample = _sample(eleven)
    kept = sfx_generator.keep_sfx(eleven, sample.name, "whoosh")
    assert kept.parent == tmp_path / "data" / "assets" / "sfx" / "whoosh"
    assert re.fullmatch(r"whoosh_un_whoosh_tres_doux_[0-9a-f]{8}\.wav", kept.name)
    assert re.fullmatch(r"[A-Za-z0-9_.-]+", kept.name)
    assert 0.35 < _seconds(kept) < 0.6, "the 0.5 s of silence at each end are gone"
    assert sfx_audio.peak_db(kept) == pytest.approx(sfx_audio.PEAK_DB, abs=0.3), "levelled like the app's sounds"
    note = json.loads(kept.with_suffix(".json").read_text(encoding="utf-8"))
    assert note["kind"] == "whoosh" and note["tier"] == "starter" and note["kept"]
    assert [v.path for v in sfx_variants("whoosh")] == [kept], "replaces every app variant of this type"
    assert [v.path.name for v in sfx_variants("impact")] == ["app.wav"], "the other types are untouched"


@requires_ffmpeg
def test_a_silent_trial_is_refused(eleven: Settings) -> None:
    folder = sfx_generator.samples_dir(eleven)
    folder.mkdir(parents=True)
    quiet = folder / "sfx_whoosh_bbbbbbbb.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=d=1", str(quiet)], check=True)
    with pytest.raises(ValueError, match="vide"):
        sfx_generator.keep_sfx(eleven, quiet.name, "whoosh")
    assert not list((Path(eleven.output_dir).parent / "data").rglob("*.wav"))


def test_a_trial_name_with_a_path_is_refused(eleven: Settings) -> None:
    sfx_generator.samples_dir(eleven).mkdir(parents=True)
    (eleven.output_dir / "secret.mp3").write_bytes(b"x")
    for bad in ("../secret.mp3", "/etc/passwd", "a/b.mp3", "sfx.wav", "absent.mp3"):
        with pytest.raises(FileNotFoundError):
            sfx_generator.keep_sfx(eleven, bad, "whoosh")


@requires_ffmpeg
def test_removing_moves_the_sound_and_its_note_and_deletes_nothing(
    eleven: Settings, shipped: Path, tmp_path: Path
) -> None:
    kept = sfx_generator.keep_sfx(eleven, _sample(eleven).name, "whoosh")
    moved = sfx_generator.remove_sfx(eleven, "whoosh", kept.name)
    assert moved == kept.parent / "_retirés" / kept.name and moved.is_file()
    assert moved.with_suffix(".json").is_file() and not kept.exists() and not kept.with_suffix(".json").exists()
    assert [v.path.name for v in sfx_variants("whoosh")] == ["app.wav"], "_retirés is ignored: the app's sound is back"
    again = sfx_generator.keep_sfx(eleven, _sample(eleven).name, "whoosh")
    assert sfx_generator.remove_sfx(eleven, "whoosh", again.name).name == again.name.replace(".wav", "_2.wav")
    for bad in ("../x.wav", "/etc/passwd", "absent.wav"):
        with pytest.raises(FileNotFoundError):
            sfx_generator.remove_sfx(eleven, "whoosh", bad)


@requires_ffmpeg
def test_the_kept_list_marks_a_long_sound_and_skips_notes_and_retired(
    eleven: Settings, shipped: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.utils import probe_duration

    monkeypatch.setattr(sfx_generator, "sfx_audio_seconds", probe_duration)
    kept = sfx_generator.keep_sfx(eleven, _sample(eleven).name, "whoosh")
    _wav(kept.parent / "long.wav", 4.6)
    sounds = {s.name: s for s in sfx_generator.list_kept(eleven)}
    assert set(sounds) == {kept.name, "long.wav"}
    assert sounds["long.wav"].too_long and not sounds[kept.name].too_long
    assert sounds[kept.name].prompt == "Un whoosh très doux !"


def test_the_shared_folder_follows_the_setting_when_there_is_one(eleven: Settings, tmp_path: Path) -> None:
    assert sfx_generator.shared_folder(eleven) == tmp_path / "data" / "assets" / "sfx"
    sfx = eleven.assembler.sfx
    if hasattr(sfx, "folder"):  # the setting of ticket #150
        sfx.folder = str(tmp_path / "mes-sons")
        assert sfx_generator.shared_folder(eleven) == tmp_path / "mes-sons"


def test_the_shared_audio_chain_is_the_one_of_the_preparation_script() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_sfx", "scripts/prepare_sfx.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.prepare_file is sfx_audio.prepare_file and module.PEAK_DB == sfx_audio.PEAK_DB


# ------------------------------------------------------------------ the app


App = tuple[TestClient, AppContext, Path]


def test_generating_asks_for_confirmation_then_starts_the_worker(app: App) -> None:  # noqa: F811
    http, _, _ = app
    body = {"kind": "whoosh", "prompt": "a soft whoosh", "duration": 0.8}
    assert http.post("/api/sfx/generate", json=body).status_code == 409, "the ElevenLabs key is needed"
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    asked = http.post("/api/sfx/generate", json=body)
    assert asked.status_code == 409
    plan = asked.json()["plan"]
    assert plan["usd_high"] == pytest.approx(0.0016) and plan["items"][0]["step"] == "sfx"
    job = http.post("/api/sfx/generate", json={**body, "confirmed": True}).json()
    assert job["command"] == ["sfx", "--generate", "whoosh", "a soft whoosh", "--duration", "0.8", "--yes"]
    assert "sk_eleven" not in json.dumps(job)


def test_generating_checks_the_limits(app: App) -> None:  # noqa: F811
    http, _, _ = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    for duration in (0.2, 10.5):
        assert (
            http.post("/api/sfx/generate", json={"kind": "whoosh", "prompt": "x", "duration": duration}).status_code
            == 422
        )
    assert http.post("/api/sfx/generate", json={"kind": "music", "prompt": "x", "duration": 1}).status_code == 422
    assert http.post("/api/sfx/generate", json={"kind": "whoosh", "prompt": "  ", "duration": 1}).status_code == 422


def test_trials_are_served_only_from_their_folder(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    folder = workdir / "output" / "sons"
    folder.mkdir(parents=True)
    (folder / "sfx_whoosh_aaaaaaaa.mp3").write_bytes(b"ID3audio")
    (workdir / "output" / "secret.mp3").write_bytes(b"secret")
    assert http.get("/api/sfx/samples/sfx_whoosh_aaaaaaaa.mp3").content == b"ID3audio"
    for bad in ("..%2Fsecret.mp3", "%2Fetc%2Fpasswd", "absent.mp3", "sfx_whoosh_aaaaaaaa.json"):
        assert http.get(f"/api/sfx/samples/{bad}").status_code == 404, bad
    assert http.post("/api/sfx/keep", json={"sample": "../secret.mp3", "kind": "whoosh"}).status_code == 404


@requires_ffmpeg
def test_the_library_lists_kept_sounds_and_the_licence_warning_for_a_free_account(
    app: App,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "sk_eleven"})
    monkeypatch.setattr("video_pipeline.balances.elevenlabs_tier", lambda *a, **k: "free")
    sample = _sample_in(workdir)
    kept = http.post("/api/sfx/keep", json={"sample": sample.name, "kind": "impact"})
    assert kept.status_code == 200, kept.text
    library = kept.json()
    assert library["warning"] == "Compte ElevenLabs gratuit : ces sons ne sont pas utilisables commercialement."
    assert library["folder"].endswith("assets/sfx") and set(library["prompts"]) == {"whoosh", "impact", "riser"}
    (sound,) = library["sounds"]
    assert sound["kind"] == "impact" and sound["too_long"] is False and sound["prompt"]
    assert http.get(sound["listen_url"]).status_code == 200
    assert http.get("/api/sfx/kept/impact/..%2F..%2Fx.wav").status_code == 404
    assert http.get("/api/sfx/kept/whoosh/" + sound["name"]).status_code == 404, "another type"
    removed = http.post("/api/sfx/remove", json={"kind": "impact", "name": sound["name"]}).json()
    assert (
        removed["sounds"] == []
        and http.post("/api/sfx/remove", json={"kind": "impact", "name": "../x"}).status_code == 404
    )


def _sample_in(workdir: Path) -> Path:
    folder = workdir / "output" / "sons"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "sfx_impact_cccccccc.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=200:d=0.5", str(path)], check=True)
    path.with_suffix(".json").write_text(json.dumps({"prompt": "deep hit"}), encoding="utf-8")
    return path


def test_the_library_without_a_key_has_no_warning_and_no_error(app: App) -> None:  # noqa: F811
    http, _, _ = app
    library = http.get("/api/sfx").json()
    assert library["tier"] == "" and library["warning"] == "" and library["sounds"] == []


def test_the_cli_asks_for_confirmation_in_a_worker(eleven: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    from video_pipeline.main import build_parser, run_command

    args = build_parser().parse_args(["sfx", "--generate", "whoosh", "a whoosh"])
    with pytest.raises(ValueError, match="--yes"):
        run_command(args, eleven)
    assert FakeEleven.calls == []
    args = build_parser().parse_args(["sfx", "--generate", "whoosh", "a whoosh", "--yes"])
    result = run_command(args, eleven)
    assert result["kind"] == "whoosh" and FakeEleven.calls[0]["duration_seconds"] == 0.8, "the default of a whoosh"
    assert "$" in capsys.readouterr().out, "the cost is shown before the call"
