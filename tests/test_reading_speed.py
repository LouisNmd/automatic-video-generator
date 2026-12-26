"""Reading speed (#530): applied after the fact to the voice as made, pauses kept, nothing paid again."""

import json
from pathlib import Path

import numpy as np
import pytest

from video_pipeline.app import store
from video_pipeline.connectors import ffmpeg as ffmpeg_runner
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import Timeline
from video_pipeline.engines.voice import pauses
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow import assembly_choice

from .conftest import requires_ffmpeg
from .test_pauses import RATE, SOUND, _silences, _sound, _timeline


def _video(run_dir: Path) -> tuple[bytes, bytes]:
    (run_dir / "voice").mkdir(parents=True)
    ffmpeg_runner.encode_mp3(_sound(*SOUND).tobytes(), RATE, run_dir / "voice.mp3")
    _timeline().save(run_dir / "timeline.json")
    return (run_dir / "voice.mp3").read_bytes(), (run_dir / "timeline.json").read_bytes()


def _heard(run_dir: Path) -> np.ndarray:
    return np.frombuffer(ffmpeg_runner.decode_pcm(run_dir / "voice.mp3", RATE), dtype=np.int16)


@requires_ffmpeg
@pytest.mark.parametrize("level", ["none", "light", "normal", "long"])
def test_speeding_up_keeps_the_silences_between_scenes(tmp_path: Path, level: str) -> None:
    _video(tmp_path)
    heard: dict[float, list[float]] = {}
    for speed in (1.0, 1.2):
        AssemblyOptions(pauses=level, speed=speed).save(tmp_path)
        pauses.apply_pauses(tmp_path, Settings())
        heard[speed] = [s for s in _silences(_heard(tmp_path)) if s > 0.15]
    assert heard[1.2] == pytest.approx(heard[1.0], abs=0.05)
    timeline = Timeline.load(tmp_path / "timeline.json")
    assert timeline.speed == 1.2
    assert ffmpeg_runner.probe_duration(tmp_path / "voice.mp3") == pytest.approx(timeline.duration, abs=0.1)


@requires_ffmpeg
def test_words_follow_the_faster_sound_to_the_last_scene(tmp_path: Path) -> None:
    _video(tmp_path)
    AssemblyOptions(pauses="normal", speed=1.2).save(tmp_path)
    assert pauses.apply_pauses(tmp_path, Settings())
    loud = pauses.levels_db(_heard(tmp_path)) > -40
    onsets = [i * pauses.FRAME for i in range(len(loud)) if loud[i] and (i == 0 or not loud[i - 1])]
    scenes = Timeline.load(tmp_path / "timeline.json").scenes
    assert [s.words[0].start for s in scenes] == pytest.approx(onsets, abs=0.07)


@requires_ffmpeg
def test_coming_back_to_one_gives_the_voice_as_made(tmp_path: Path) -> None:
    original = _video(tmp_path)
    for speed in (1.2, 1.1, 1.0):
        assembly_choice.store(tmp_path, Settings(), assembly_choice.AssemblyChoice(speed=speed))
    assert ((tmp_path / "voice.mp3").read_bytes(), (tmp_path / "timeline.json").read_bytes()) == original
    with pytest.raises(ValueError, match="hors limites"):
        assembly_choice.store(tmp_path, Settings(), assembly_choice.AssemblyChoice(speed=1.5))


def test_a_take_paid_at_another_speed_is_recognised_and_capped(tmp_path: Path) -> None:
    generator = VoiceGenerator(Settings())
    texts = ["Une phrase.", "Une autre."]
    old = generator._take_key(generator.take_text(texts), speed=1.1)
    assert generator.take_speed(old, texts) == 1.1 and generator.take_matches(old, texts)
    assert generator.take_speed(old, ["Autre chose."]) is None
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "take.json").write_text(json.dumps({"key": old}), encoding="utf-8")
    (tmp_path / "script.json").write_text(json.dumps({"scenes": [{"text": t} for t in texts]}), encoding="utf-8")
    assert pauses.made_at_speed(tmp_path, Settings()) == 1.1
    # The choice applies on top of it, and the voice is never played faster than 1.2 in all.
    assert pauses.speed_factor(1.05, 1.1) == 1.05
    assert pauses.speed_factor(1.2, 1.1) == pytest.approx(1.2 / 1.1, abs=1e-3)
    assert pauses.speed_factor(1.15, 1.2) == 1.0 and pauses.speed_factor(None, 1.1) == 1.0


def test_the_speed_setting_never_buys_a_new_take() -> None:
    slow, fast = Settings(), Settings()
    slow.voice.speed, fast.voice.speed = 1.0, 1.2
    assert VoiceGenerator(slow)._take_key("t") == VoiceGenerator(fast)._take_key("t")


@pytest.mark.parametrize(("stored", "expected"), [(1.0, 1.15), (1.05, 1.05)])
def test_the_old_default_stored_by_the_app_moves_once(stored: float, expected: float) -> None:
    path = store.settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"voice": {"speed": stored}}), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["voice"]["speed"] == expected
    path.write_text(json.dumps({"voice": {"speed": 1.0}}), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["voice"]["speed"] == 1.0, "chosen again afterwards, it is kept"
