"""Reading speed (#530) and pauses between scenes (#498), applied after the fact to a voice already paid.

The voice as it was made is kept in ``voice/base.mp3``; ``voice.mp3`` and ``timeline.json`` are always rebuilt from
it, so changing a choice never adds up and speed 1 with « none » gives the original back. A silence is only
completed up to the wanted length, never shortened, and it is inserted inside a real silence found in the sound:
the scene boundary of
``timeline.json`` falls at the end of the silence, sometimes on the next word, where cutting would chop it.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from ...connectors import ffmpeg as ffmpeg_runner
from ...core import run_files
from ...core import run_state as rs
from ...core.assembly_options import MAX_SPEED, AssemblyOptions
from ...core.config import PauseLevel, Settings
from ...core.delivery import scene_deliveries
from ...core.files import read_json, write_json_atomic
from ...core.hashing import sha256_file
from ...core.timeline import SceneTiming, Timeline, WordTiming
from .silent_edits import heard_texts, retext
from .voice_generator import TAKE_DATA, VoiceGenerator, scene_beats

if TYPE_CHECKING:  # NumPy is loaded late: the local server starts without it
    import numpy as np

BASE = "base.mp3"
BASE_DATA = "base.json"
RATE = 44100
#: Step of the level measure (s), and the shortest silence something may be inserted in (s).
FRAME = 0.01
MIN_SILENCE = 0.08
#: A silence is this far below the level of the voice (90th percentile of the frames), in dB.
SILENCE_BELOW_VOICE = 28.0


@dataclass(frozen=True)
class Cut:
    """Where ``added`` samples of silence go, after scene ``scene``."""

    scene: int
    sample: int
    added: int


def targets(beats: list[str | None], level: PauseLevel) -> list[float]:
    """The silence wanted after each scene but the last (0 = left as it is). Never anything after the hook."""
    wanted = []
    for i, (here, after) in enumerate(pairwise(beats)):
        if i == 0 or here == "hook":
            wanted.append(0.0)
        elif after == "payoff" and here != "payoff":
            wanted.append(level.before_payoff)
        elif here != after:
            wanted.append(level.beat_change)
        else:
            wanted.append(level.same_beat)
    return wanted


def levels_db(samples: np.ndarray) -> np.ndarray:
    """The level (dB, 0 = full scale) of every 10 ms of 16-bit mono ``samples``."""
    # Late: NumPy is loaded on demand.
    import numpy as np

    size = int(RATE * FRAME)
    count = len(samples) // size
    frames = samples[: count * size].reshape(count, size).astype(np.float64) / 32768.0
    rms = np.sqrt(np.mean(frames**2, axis=1)) if count else np.zeros(0)
    levels: np.ndarray = 20 * np.log10(np.maximum(rms, 1e-6))
    return levels


def silence_in(
    levels: np.ndarray, start: float, end: float, threshold: float, minimum: float = MIN_SILENCE
) -> tuple[int, float] | None:
    """The quietest sample of the longest silence between ``start`` and ``end`` (s), and that silence's length (s).

    None without a silence of at least ``minimum``.
    """
    # Late: NumPy is loaded on demand.
    import numpy as np

    first, last = max(0, int(start / FRAME)), min(len(levels), int(np.ceil(end / FRAME)))
    best = (0, 0)
    run = first
    for i in range(first, last + 1):
        if i < last and levels[i] < threshold:
            continue
        if i - run > best[1] - best[0]:
            best = (run, i)
        run = i + 1
    length = (best[1] - best[0]) * FRAME
    if length < minimum - 1e-9:
        return None
    part = levels[best[0] : best[1]]
    # Among equally quiet frames, the middle one.
    quiet = np.flatnonzero(part <= part.min() + 0.5)
    frame = best[0] + int(quiet[len(quiet) // 2])
    return int((frame + 0.5) * FRAME * RATE), length


def _real(words: list[WordTiming]) -> list[WordTiming]:
    """The words that are heard: « ? » or « » » alone have no letter and would hide half of the silence."""
    return [w for w in words if any(c.isalnum() for c in w.text)]


def silences(
    samples: np.ndarray, scenes: list[SceneTiming], minimum: float = MIN_SILENCE
) -> list[tuple[int, float] | None]:
    """The real silence after each scene but the last (see :func:`silence_in`), None where there is none."""
    # Late: NumPy is loaded on demand.
    import numpy as np

    levels = levels_db(samples)
    if not len(levels):
        return [None] * (len(scenes) - 1)
    threshold = float(np.percentile(levels, 90)) - SILENCE_BELOW_VOICE
    found: list[tuple[int, float] | None] = []
    for here, after in pairwise(scenes):
        before, next_words = _real(here.words), _real(after.words)
        if before and next_words:
            found.append(silence_in(levels, before[-1].start, next_words[0].end, threshold, minimum))
        else:
            found.append(None)
    return found


def find_cuts(
    samples: np.ndarray, scenes: list[SceneTiming], wanted: list[float], minimum: float = MIN_SILENCE
) -> list[Cut]:
    """Where to insert what, so that each silence reaches its target."""
    cuts = []
    for i, (target, found) in enumerate(zip(wanted, silences(samples, scenes, minimum), strict=False)):
        if target <= 0:
            continue
        if found is None:
            logger.warning(f"Pauses : pas de vrai silence après la scène {i + 1}, rien n'y est ajouté")
            continue
        sample, length = found
        added = round((target - length) * RATE)
        if added > 0:
            cuts.append(Cut(i, sample, added))
    return cuts


def insert(samples: np.ndarray, cuts: list[Cut]) -> np.ndarray:
    """``samples`` with the silence of each cut."""
    # Late: NumPy is loaded on demand.
    import numpy as np

    parts, done = [], 0
    for cut in sorted(cuts, key=lambda c: c.sample):
        parts += [samples[done : cut.sample], np.zeros(cut.added, dtype=samples.dtype)]
        done = cut.sample
    return np.concatenate([*parts, samples[done:]])


def shifted(base: Timeline, cuts: list[Cut]) -> Timeline:
    """``base`` with the words and the scenes moved by the silences. A pause belongs to the scene that ends."""
    added = {cut.scene: cut.added / RATE for cut in cuts}
    at = {cut.scene: cut.sample / RATE for cut in cuts}
    bounds, before = [base.scenes[0].start], 0.0
    for i, scene in enumerate(base.scenes):
        before += added.get(i, 0.0)
        end = scene.start + scene.duration
        # The picture changes after the inserted silence, even when the old boundary was before it.
        bounds.append(max(end, at.get(i, end)) + before)
    bounds[-1] = base.scenes[-1].start + base.scenes[-1].duration + before
    scenes, before = [], 0.0
    for i, scene in enumerate(base.scenes):
        words = [w.model_copy(update={"start": w.start + before, "end": w.end + before}) for w in scene.words]
        update: dict[str, Any] = {"words": words}
        if cuts:
            update |= {"start": bounds[i], "duration": bounds[i + 1] - bounds[i], "pause": added.get(i, 0.0)}
        scenes.append(scene.model_copy(update=update))
        before += added.get(i, 0.0)
    return base.model_copy(update={"scenes": scenes})


def sped(base: Timeline, speed: float) -> Timeline:
    """The timings of ``base`` once its sound is played ``speed`` times faster."""
    if speed == 1.0:
        return base
    scenes = [
        scene.model_copy(
            update={
                "start": scene.start / speed,
                "duration": scene.duration / speed,
                "words": [w.model_copy(update={"start": w.start / speed, "end": w.end / speed}) for w in scene.words],
            }
        )
        for scene in base.scenes
    ]
    return base.model_copy(update={"scenes": scenes, "speed": speed})


def made_at_speed(run_dir: Path, settings: Settings) -> float:
    """The speed the voice of this run was made at: 1, except for a take paid before #530 at another speed."""
    record = _record(run_dir)
    voice = run_dir / rs.VOICE
    known = [record.get("base"), *record.get("outputs", [])] if record and "take_speed" in record else []
    if record and known and voice.exists() and sha256_file(voice) in known:
        return float(record["take_speed"])
    cached = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA)
    if not isinstance(cached, dict) or not cached.get("key"):
        return 1.0
    try:
        scenes = run_files.read_script(run_dir).get("scenes") or []
    except ValueError:
        return 1.0
    texts = [str(s.get("text", "")) if isinstance(s, dict) else "" for s in scenes]
    found = VoiceGenerator(settings).take_speed(
        cached["key"], heard_texts(cached, texts), scene_beats(scenes), scene_deliveries(scenes)
    )
    return found or 1.0


def speed_factor(chosen: float | None, made_at: float) -> float:
    """What is applied to a voice made at ``made_at`` for the speed ``chosen``: never past ``MAX_SPEED`` in all."""
    wanted = chosen or 1.0
    if wanted <= 1.0:
        return wanted
    return max(1.0, min(wanted, round(MAX_SPEED / made_at, 4)))


def _with_texts(base: Timeline, current: Timeline) -> Timeline:
    """``base`` showing the texts of ``current``: a silent correction (#302) may have been saved since."""
    scenes = []
    for scene, now in zip(base.scenes, current.scenes, strict=True):
        if scene.text != now.text:
            scene = scene.model_copy(update={"words": retext(scene.words, now.text), "text": now.text})
        scenes.append(scene)
    return base.model_copy(update={"scenes": scenes})


def _beats(run_dir: Path, count: int) -> list[str | None]:
    try:
        scenes = run_files.read_script(run_dir).get("scenes") or []
    except ValueError:
        scenes = []
    beats = [s.get("beat") if isinstance(s, dict) else None for s in scenes]
    return [*beats, *[None] * count][:count]


def _record(run_dir: Path) -> dict[str, Any] | None:
    data = read_json(run_dir / rs.VOICE_DIR / BASE_DATA)
    return data if isinstance(data, dict) else None


def unpaused_hash(run_dir: Path) -> str:
    """The hash of the voice without its pauses: adding them is not a new voice."""
    current = sha256_file(run_dir / rs.VOICE)
    record = _record(run_dir)
    if record and current in record.get("outputs", []):
        return str(record["base"])
    return current


def apply_pauses(run_dir: Path, settings: Settings) -> bool:
    """Give ``voice.mp3`` and ``timeline.json`` the reading speed and the pauses chosen for this video. Free; returns
    whether they changed.

    The speed (#530) is applied to the voice as made, then each silence between two scenes is completed up to the
    longer of the pause wanted and the silence of the original voice: speeding up never shortens a pause.

    To be called under the run lock. A video that asks for neither and never did is not touched.
    """
    # Late: NumPy is loaded on demand.
    import numpy as np

    voice, timeline_path = run_dir / rs.VOICE, run_dir / rs.TIMELINE
    if not voice.exists() or not timeline_path.exists():
        return False
    options = AssemblyOptions.load(run_dir)
    level = settings.pauses.level(options.pauses)
    current = Timeline.load(timeline_path)
    base_path, data_path = run_dir / rs.VOICE_DIR / BASE, run_dir / rs.VOICE_DIR / BASE_DATA
    record = _record(run_dir)
    digest = sha256_file(voice)
    base: Timeline | None = None
    if record and base_path.exists() and digest in [record.get("base"), *record.get("outputs", [])]:
        stored = Timeline.model_validate(record["timeline"])
        base = stored if len(stored.scenes) == len(current.scenes) else None
    if base is None:
        if level is None and (options.speed or 1.0) == 1.0:
            return False
        if current.speed != 1.0 or any(scene.pause for scene in current.scenes):
            logger.warning("Pauses : la voix et son minutage ne vont plus ensemble, relancez l'étape « Voix »")
            return False
        take_speed = made_at_speed(run_dir, settings)
        base_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(voice, base_path)
        base, record = current, {"base": digest, "outputs": [], "take_speed": take_speed}
    assert record is not None
    if "take_speed" not in record:  # pauses added before #530
        record["take_speed"] = made_at_speed(run_dir, settings)
    base = _with_texts(base, current)
    wanted = targets(_beats(run_dir, len(base.scenes)), level) if level else []
    speed = speed_factor(options.speed, float(record["take_speed"]))
    if (
        digest == (record.get("outputs") or [None])[-1]
        and record.get("targets") == wanted
        and record.get("speed", 1.0) == speed
        and [s.pause for s in current.scenes] == record.get("pauses")
    ):
        return False

    temporary = voice.with_name("voice.pauses.mp3")
    cuts: list[Cut] = []
    samples = None
    timeline = sped(base, speed)
    if wanted or speed != 1.0:
        samples = np.frombuffer(ffmpeg_runner.decode_pcm(base_path, RATE, speed), dtype=np.int16)
        floors = wanted
        if speed != 1.0:
            original = np.frombuffer(ffmpeg_runner.decode_pcm(base_path, RATE), dtype=np.int16)
            lengths = [found[1] if found else 0.0 for found in silences(original, base.scenes)]
            floors = [max(a, b) for a, b in zip(wanted or [0.0] * len(lengths), lengths, strict=True)]
        cuts = find_cuts(samples, timeline.scenes, floors, MIN_SILENCE / speed)
    if samples is not None and (cuts or speed != 1.0):
        ffmpeg_runner.encode_mp3(insert(samples, cuts).tobytes(), RATE, temporary)
    else:
        shutil.copyfile(base_path, temporary)
    result = shifted(timeline, cuts)
    output = sha256_file(temporary)
    # The record first, naming the old and the new voice: stopped at any point, the base stays the right one.
    record |= {
        "outputs": [digest, output],
        "targets": wanted,
        "speed": speed,
        "pauses": [s.pause for s in result.scenes],
        "timeline": base.model_dump(mode="json"),
    }
    write_json_atomic(data_path, record)
    os.replace(temporary, voice)
    written = timeline_path.with_name("timeline.pauses.json")
    result.save(written)
    os.replace(written, timeline_path)
    logger.info(f"Voix : vitesse {speed:g}, {sum(cut.added for cut in cuts) / RATE:.1f} s de silences ajoutées")
    return True


def with_pauses(run_dir: Path, settings: Settings, timeline: Timeline) -> Timeline:
    """``timeline``, just saved by the voice step, as it is once the pauses of the video are applied."""
    return Timeline.load(run_dir / rs.TIMELINE) if apply_pauses(run_dir, settings) else timeline
