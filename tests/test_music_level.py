"""The background music is louder by default, without reopening the validated videos (#327)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from video_pipeline.app import store
from video_pipeline.core.config import Settings
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.workflow import fingerprints

from .conftest import requires_ffmpeg

OLD = {"music_volume": 0.15, "threshold": 0.05, "ratio": 8.0}


def _with_old_levels() -> Settings:
    settings = Settings()
    settings.assembler.music_volume = OLD["music_volume"]
    settings.assembler.ducking.threshold = OLD["threshold"]
    settings.assembler.ducking.ratio = OLD["ratio"]
    return settings


def test_the_stored_old_levels_follow_once_and_a_chosen_one_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path))
    store.save_config(store.AppConfig(caption_font_migrated=True, reading_limit_migrated=True))
    stored = {"assembler": {"music_volume": 0.15, "ducking": {"threshold": 0.05, "ratio": 4.0}}}
    store.settings_path().write_text(json.dumps(stored), encoding="utf-8")
    store.migrate_settings()
    moved = store.stored_settings_data()["assembler"]
    assert moved == {"music_volume": 0.3, "ducking": {"threshold": 0.1, "ratio": 4.0}}
    store.settings_path().write_text(json.dumps(stored), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data() == stored  # the old value chosen again is kept


def test_the_new_defaults_hash_like_the_old_ones_and_a_change_still_counts() -> None:
    hashed = fingerprints._assembler_choices(Settings().assembler, False)
    assert hashed["music_volume"] == OLD["music_volume"]
    assert hashed["ducking"]["threshold"] == OLD["threshold"] and hashed["ducking"]["ratio"] == OLD["ratio"]
    changed = fingerprints._assembler_choices(_with_old_levels().assembler, False)
    assert changed["music_volume"] != hashed["music_volume"]
    assert changed["ducking"] != hashed["ducking"]


def _loudness(settings: Settings, folder: Path) -> tuple[float, float]:
    """Integrated loudness (LUFS) of the voice and of the ducked music, on generated noises."""
    graph = Assembler(settings)._audio_filters(8.0, True, 0.0, voice_input=0, music_input=1)
    assert graph[-1].startswith("[voice][music]amix")
    for name, level in (("voice", 0.5), ("music", 0.3)):
        noise = f"anoisesrc=color=pink:seed=1:amplitude={level}:duration=8"
        source = folder / f"{name}.wav"
        subprocess.run([ffmpeg(), "-y", "-f", "lavfi", "-i", noise, str(source)], capture_output=True, check=True)
    levels = []
    for kept, dropped in (("voice", "music"), ("music", "voice")):
        # One measure per run: two meters in one command print their summaries in no promised order.
        measured = [*graph[:-1], f"[{kept}]ebur128[out]", f"[{dropped}]anullsink"]
        command = [ffmpeg(), "-hide_banner", "-nostats", "-i", str(folder / "voice.wav")]
        command += ["-i", str(folder / "music.wav"), "-filter_complex", ";".join(measured), "-map", "[out]"]
        log = subprocess.run([*command, "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
        levels.append(float(re.findall(r"I:\s+(-?[\d.]+) LUFS\s+Threshold", log)[-1]))
    return levels[0], levels[1]


@requires_ffmpeg
def test_the_music_is_louder_under_the_voice_and_stays_well_below_it(tmp_path: Path) -> None:
    voice, music = _loudness(Settings(), tmp_path)
    _, before = _loudness(_with_old_levels(), tmp_path)
    print(f"voix {voice}, musique {music}, avant {before}")
    assert music > before + 6
    assert voice - music >= 14
