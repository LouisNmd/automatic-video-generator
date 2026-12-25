"""Pauses between scenes (#498): inserted in real silence, rebuilt from the voice as made, nothing paid again."""

import json
from pathlib import Path

import numpy as np
import pytest

from video_pipeline.connectors import ffmpeg as ffmpeg_runner
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.sound import ambience
from video_pipeline.engines.voice import pauses
from video_pipeline.workflow import assembly_choice, fingerprints

RATE = pauses.RATE
ROOT = Path(__file__).resolve().parents[1]


def _sound(*parts: tuple[float, bool]) -> np.ndarray:
    """(seconds, spoken) pieces: a tone when spoken, digital silence else."""
    out = []
    for seconds, spoken in parts:
        t = np.arange(int(seconds * RATE)) / RATE
        out.append((np.sin(2 * np.pi * 220 * t) * (8000 if spoken else 0)).astype(np.int16))
    return np.concatenate(out)


def _scene(index: int, start: float, duration: float, *words: tuple[str, float, float]) -> SceneTiming:
    return SceneTiming(
        index=index,
        text=" ".join(w[0] for w in words),
        audio_path="take.mp3",
        start=start,
        duration=duration,
        words=[WordTiming(text=t, start=a, end=b) for t, a, b in words],
    )


# Speech 0-1 and 1.5-2.5, then 2.8-3.8 and 4.2-5.2. The boundaries fall on the next word, as ElevenLabs gives them,
# and a lone « » » sits inside the second silence.
SOUND = ((1.0, True), (0.5, False), (1.0, True), (0.3, False), (1.0, True), (0.4, False), (1.0, True))


def _timeline() -> Timeline:
    return Timeline(
        voice_engine="elevenlabs",
        scenes=[
            _scene(0, 0.0, 1.55, ("un", 0.0, 1.0)),
            _scene(1, 1.55, 1.3, ("deux", 1.5, 2.5)),
            _scene(2, 2.85, 1.4, ("trois", 2.8, 3.8), ("»", 4.0, 4.1)),
            _scene(3, 4.25, 0.95, ("quatre", 4.2, 5.2)),
        ],
    )


def _silences(samples: np.ndarray) -> list[float]:
    quiet = pauses.levels_db(samples) < -40
    found, run = [], 0
    for q in [*quiet, False]:
        if q:
            run += 1
        elif run:
            found.append(run * pauses.FRAME)
            run = 0
    return found


def test_targets_leave_the_hook_and_mark_the_payoff() -> None:
    level = Settings().pauses.normal
    beats = ["hook", "context", "context", "turn", "payoff", "payoff"]
    assert pauses.targets(beats, level) == [0.0, 0.9, 1.3, 1.5, 0.9]


def test_silence_is_completed_inside_the_silence() -> None:
    samples, timeline = _sound(*SOUND), _timeline()
    cuts = pauses.find_cuts(samples, timeline.scenes, [0.0, 0.9, 1.5])
    out = pauses.insert(samples, cuts)
    assert _silences(out) == pytest.approx([0.5, 0.9, 1.5], abs=0.05)
    # No sound was cut: the same samples are still there.
    assert np.array_equal(out[out != 0], samples[samples != 0])


def test_a_long_enough_silence_is_not_shortened_and_none_is_left_alone() -> None:
    samples, timeline = _sound(*SOUND), _timeline()
    assert pauses.find_cuts(samples, timeline.scenes, [0.2, 0.0, 0.0]) == []
    flat = _sound((5.2, True))
    assert pauses.find_cuts(flat, timeline.scenes, [0.9, 0.9, 0.9]) == []


def test_words_and_scenes_move_exactly() -> None:
    samples, timeline = _sound(*SOUND), _timeline()
    cuts = pauses.find_cuts(samples, timeline.scenes, [0.0, 0.9, 1.5])
    moved = pauses.shifted(timeline, cuts)
    first, second = (c.added / RATE for c in cuts)
    assert moved.duration == pytest.approx(timeline.duration + first + second)
    assert [s.pause for s in moved.scenes] == pytest.approx([0.0, first, second, 0.0])
    assert moved.scenes[2].words[0].start == pytest.approx(2.8 + first)
    assert moved.scenes[3].words[0].start == pytest.approx(4.2 + first + second)
    for before, after in zip(moved.scenes, moved.scenes[1:], strict=False):
        assert before.end == pytest.approx(after.start)


def test_levels_never_add_up(tmp_path: Path) -> None:
    (tmp_path / "voice").mkdir()
    ffmpeg_runner.encode_mp3(_sound(*SOUND).tobytes(), RATE, tmp_path / "voice.mp3")
    _timeline().save(tmp_path / "timeline.json")
    original = (tmp_path / "voice.mp3").read_bytes(), (tmp_path / "timeline.json").read_bytes()
    settings = Settings()

    # A video that never asked for pauses is not touched.
    assert not pauses.apply_pauses(tmp_path, settings)
    assert not (tmp_path / "voice" / pauses.BASE).exists()

    for name in ("long", "light"):
        AssemblyOptions(pauses=name).save(tmp_path)
        assert pauses.apply_pauses(tmp_path, settings)
        assert not pauses.apply_pauses(tmp_path, settings)
        timeline = Timeline.load(tmp_path / "timeline.json")
        assert ffmpeg_runner.probe_duration(tmp_path / "voice.mp3") == pytest.approx(timeline.duration, abs=0.1)
        assert pauses.unpaused_hash(tmp_path) == pauses.sha256_file(tmp_path / "voice" / pauses.BASE)

    AssemblyOptions(pauses="none").save(tmp_path)
    assert pauses.apply_pauses(tmp_path, settings)
    assert ((tmp_path / "voice.mp3").read_bytes(), (tmp_path / "timeline.json").read_bytes()) == original


def test_choosing_pauses_relights_the_edit_and_leaves_the_paid_work(tmp_path: Path) -> None:
    script = (ROOT / "examples/script_example.json").read_text(encoding="utf-8")
    raw = json.loads(script)
    base = raw["scenes"][0]
    beats = ("hook", "context", "turn", "payoff")
    raw["scenes"] = [
        {**base, "text": w, "beat": b} for w, b in zip(("un", "deux", "trois", "quatre"), beats, strict=True)
    ]
    (tmp_path / "script.json").write_text(json.dumps(raw), encoding="utf-8")
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "take.json").write_text('{"key": "k"}', encoding="utf-8")
    ffmpeg_runner.encode_mp3(_sound(*SOUND).tobytes(), RATE, tmp_path / "voice.mp3")
    _timeline().save(tmp_path / "timeline.json")
    settings = Settings()
    voice = fingerprints.fingerprint(tmp_path, settings, "voice")
    edit = fingerprints.edit_fingerprint(tmp_path, settings)
    spoken = ambience.scene_durations(tmp_path)

    assembly_choice.store(tmp_path, settings, assembly_choice.AssemblyChoice(pauses="normal"))

    timeline = Timeline.load(tmp_path / "timeline.json")
    assert sum(s.pause for s in timeline.scenes) > 1
    assert fingerprints.fingerprint(tmp_path, settings, "voice") == voice
    assert fingerprints.edit_fingerprint(tmp_path, settings) != edit
    # What a paid clip or sound has to cover did not grow.
    assert ambience.scene_durations(tmp_path) == pytest.approx(spoken, abs=0.001)
    # Another choice of the Montage keeps the pauses.
    assembly_choice.store(tmp_path, settings, assembly_choice.AssemblyChoice(flash_scenes=[1]))
    assert AssemblyOptions.load(tmp_path).pauses == "normal"
    with pytest.raises(ValueError, match="Pauses inconnues"):
        assembly_choice.store(tmp_path, settings, assembly_choice.AssemblyChoice(pauses="huge"))
