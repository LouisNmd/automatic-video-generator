"""Background sound of a scene (#276): translation, one paid call per text and length, mixing under the voice."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.connectors import elevenlabs
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.montage.captions import build_ass
from video_pipeline.engines.montage.effects import Background
from video_pipeline.engines.publishing.base import PostContent
from video_pipeline.engines.sound import ambience
from video_pipeline.workflow import validation
from video_pipeline.workflow.quality import collect

from .conftest import make_tone, requires_ffmpeg

SUFFIX = ", continuous ambience, no music, no voice"


def _run(tmp_path: Path, durations: tuple[float, ...] = (3.0, 2.0)) -> Path:
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    scenes, start = [], 0.0
    for i, d in enumerate(durations):
        scenes.append(SceneTiming(index=i, text="Texte.", audio_path="voice.mp3", start=start, duration=d))
        start += d
    (run / "timeline.json").write_text(Timeline(voice_engine="test", scenes=scenes).model_dump_json(), "utf-8")
    return run


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Fake Haiku and ElevenLabs: what was translated and what was generated."""
    made: dict[str, list[Any]] = {"translate": [], "sound": []}

    def parse(self: Any, system: str, user: str, schema: Any, **kwargs: Any) -> Any:
        made["translate"].append(user)
        return schema(english="seagulls and waves")

    def sound(settings: Settings, prompt: str, seconds: float, model: str) -> tuple[bytes, dict[str, str]]:
        made["sound"].append((prompt, seconds))
        return b"mp3-%d" % len(made["sound"]), {}

    monkeypatch.setattr("video_pipeline.connectors.claude.LLMClient.__init__", lambda self, settings: None)
    monkeypatch.setattr("video_pipeline.connectors.claude.LLMClient.parse", parse)
    monkeypatch.setattr(elevenlabs, "sound", sound)
    monkeypatch.setattr("video_pipeline.connectors.balances.elevenlabs_tier", lambda *a, **k: "starter")
    return made


def _settings() -> Settings:
    return Settings(elevenlabs_api_key="k")


def test_the_english_text_and_the_scene_length_are_sent_once(tmp_path: Path, calls: dict[str, list[Any]]) -> None:
    run = _run(tmp_path)
    entry = ambience.generate(_settings(), run, 0, "des mouettes")
    assert calls["sound"] == [("seagulls and waves" + SUFFIX, 3.5)]
    assert (entry.anglais, entry.traduit, entry.fichier) == (
        "seagulls and waves" + SUFFIX,
        True,
        "ambiance/scene_00.mp3",
    )
    assert entry.sha256 and ambience.used(run)[0][1].sha256 == entry.sha256
    ambience.generate(_settings(), run, 0, "des mouettes")
    assert len(calls["sound"]) == 1 and len(calls["translate"]) == 1, "same text and length: nothing is paid again"


def test_a_new_draw_and_a_removal_keep_the_old_files(tmp_path: Path, calls: dict[str, list[Any]]) -> None:
    run = _run(tmp_path)
    first = ambience.generate(_settings(), run, 0, "des mouettes")
    ambience.generate(_settings(), run, 0, force=True)
    assert len(calls["sound"]) == 2 and len(calls["translate"]) == 1
    assert [p.read_bytes() for p in (run / "ambiance" / "_remplacés").iterdir()] == [b"mp3-1"]
    ambience.remove(run, 0)
    assert not ambience.used(run) and ambience.removed(run, 0)
    assert [p.read_bytes() for p in (run / "ambiance" / "_retirés").iterdir()] == [b"mp3-2"]
    ambience.generate(_settings(), run, 0, "des mouettes")
    assert len(calls["sound"]) == 2, "an archived sound of the same text and length is brought back"
    assert ambience.scene_file(run, first) is not None


def test_a_failed_translation_sends_the_typed_text(
    tmp_path: Path, calls: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("quota")

    monkeypatch.setattr("video_pipeline.connectors.claude.LLMClient.parse", broken)
    entry = ambience.generate(_settings(), _run(tmp_path), 1, "des mouettes")
    assert not entry.traduit and calls["sound"] == [("des mouettes" + SUFFIX, 2.5)]


def test_errors_are_said_in_french(
    tmp_path: Path, calls: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="Générez d'abord la voix"):
        ambience.generate(_settings(), tmp_path, 0, "vent")
    run = _run(tmp_path)
    for scene, text, message in ((0, "  ", "Décrivez le son"), (7, "vent", "inconnue")):
        with pytest.raises(ValueError, match=message):
            ambience.generate(_settings(), run, scene, text)
    monkeypatch.setattr(elevenlabs, "explain_sound", lambda error: "Solde ElevenLabs épuisé.")

    def refused(*args: Any) -> Any:
        raise RuntimeError("402")

    monkeypatch.setattr(elevenlabs, "sound", refused)
    with pytest.raises(RuntimeError, match="Solde ElevenLabs épuisé"):
        ambience.generate(_settings(), run, 0, "vent")
    assert not ambience.used(run)


def test_only_a_used_sound_changes_fingerprints_credits_and_caption(
    tmp_path: Path, calls: dict[str, list[Any]]
) -> None:
    run = _run(tmp_path)
    before = validation.edit_fingerprint(run, _settings())
    louder = Settings.model_validate({"assembler": {"ambience": {"ambience_volume": 1.0}}})
    assert validation.edit_fingerprint(run, louder) == before, "without any sound, its settings change nothing"
    ambience.generate(_settings(), run, 0, "des mouettes")
    used = validation.edit_fingerprint(run, _settings())
    assert used != before
    ambience.write_credit(run)
    assert ambience.CREDIT in (run / "credits.txt").read_text("utf-8")
    (run / "final.mp4").write_bytes(b"x")
    (run / "script.json").write_text(json.dumps({"title": "T"}), "utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("video_pipeline.engines.publishing.base.probe_duration", lambda path: 5.0)
        assert "Bruitages générés par IA." in PostContent.from_run(run).caption
    ambience.update(run, 0, enabled=False)
    assert validation.edit_fingerprint(run, _settings()) == before
    ambience.write_credit(run)
    assert ambience.CREDIT not in (run / "credits.txt").read_text("utf-8")


def test_a_sound_shorter_than_its_scene_is_reported(tmp_path: Path, calls: dict[str, list[Any]]) -> None:
    run = _run(tmp_path)
    ambience.generate(_settings(), run, 0, "vent")
    _run(tmp_path, (6.0, 2.0))  # the voice changed
    short = ambience.short_sounds(run)
    assert [scene for scene, _ in short] == [0]
    found = collect(_settings(), None, [], [], None, [], None, sound_warnings=short)
    assert [(w.scene, w.rule, w.level) for w in found] == [(0, "", "watch")]


def test_the_command_is_unchanged_without_a_sound_and_ducks_with_one() -> None:
    assembler = Assembler(Settings())
    args = (Path("video.mp4"), Path("voice.mp3"), Path("out.mp4"), 5.0)
    plain = assembler.build_mux_command(*args)
    assert assembler.build_mux_command(*args, backgrounds=[]) == plain
    graph = assembler.build_mux_command(*args, backgrounds=[Background(Path("a.mp3"), 3.0, 2.0)])
    text = graph[graph.index("-filter_complex") + 1]
    assert "adelay=3000:all=1" in text and "sidechaincompress" in text and "[2:a]atrim=duration=2.000" in text


def _level(video: Path, start: float, length: float) -> float:
    """Mean volume (dB) of a part of the audio."""
    out = subprocess.run(
        [
            "ffmpeg",
            "-ss",
            str(start),
            "-t",
            str(length),
            "-i",
            str(video),
            "-vn",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    return float(out.split("mean_volume:")[1].split("dB")[0])


@requires_ffmpeg
@pytest.mark.parametrize("music", [False, True])
def test_the_sound_is_heard_in_its_scene_only_and_nothing_moves(tmp_path: Path, music: bool) -> None:
    settings = Settings()
    assembler = Assembler(settings)
    video = tmp_path / "video.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=270x480:r=30:d=5", str(video)], check=True
    )
    silence = tmp_path / "voice.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "5", str(silence)],
        check=True,
    )
    tone = make_tone(tmp_path / "tone.wav", 3.0)
    track = make_tone(tmp_path / "music.wav", 1.0) if music else None
    out = tmp_path / "out.mp4"
    cmd = assembler.build_mux_command(video, silence, out, 5.0, track, backgrounds=[Background(tone, 3.0, 2.0)])
    subprocess.run(cmd, check=True, capture_output=True)
    assert _level(out, 3.3, 1.4) > _level(out, 1.0, 1.0) + 3
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert abs(float(probe.stdout) - 5.0) < 0.1


@pytest.mark.slow
@requires_ffmpeg
def test_the_preview_and_the_video_from_segments_carry_the_sound(
    tmp_path: Path, calls: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.engines.montage.scene_render import assemble_from_segments, render_preview

    from .test_scene_render import _run as segment_run
    from .test_scene_render import _settings as segment_settings

    def sound(settings: Settings, prompt: str, seconds: float, model: str) -> tuple[bytes, dict[str, str]]:
        return make_tone(tmp_path / "made.mp3", seconds).read_bytes(), {}

    monkeypatch.setattr(elevenlabs, "sound", sound)
    settings = segment_settings()
    settings.elevenlabs_api_key = "k"
    run = segment_run(tmp_path)
    (run / "captions.ass").write_text(build_ass([], settings.captions, (270, 480)), "utf-8")
    plain = tmp_path / "plain.mp4"
    assemble_from_segments(settings, run, plain)
    before = render_preview(settings, run, 1).read_bytes()
    ambience.generate(settings, run, 1, "vent")
    mixed = tmp_path / "mixed.mp4"
    assemble_from_segments(settings, run, mixed)
    assert render_preview(settings, run, 1).read_bytes() != before
    assert _duration(mixed) == _duration(plain) and mixed.read_bytes() != plain.read_bytes()


def _duration(video: Path) -> str:
    return subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
