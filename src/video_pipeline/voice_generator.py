"""Voice generator: the voice-over and the time of every spoken word.

ElevenLabs reads the whole script in **one take**: the intonation then flows
from one sentence to the next like a real narrator, instead of restarting
every few seconds as when each scene is voiced separately. The character
timings returned with the audio (``with-timestamps``) give the start of every
scene and every word, so images and captions stay in sync.

With ``eleven_v3`` / ``eleven_v4``, a delivery direction (an audio tag such
as ``[Captivating storytelling]``) is placed before the text; it is never read
aloud and never reaches the captions. These models have no speed setting, so
``voice.speed`` is then applied afterwards with ffmpeg (pitch preserved).

edge-tts is the free fallback: one clip per scene (``WordBoundary`` events),
joined with a short pause.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .core import costs, events
from .core.config import Settings, missing_setting
from .core.timeline import SceneTiming, Timeline, WordTiming, estimate_words, words_from_characters
from .core.tools import ffmpeg
from .silent_edits import heard_texts, retext
from .utils import probe_duration

# edge-tts reports offsets in 100-nanosecond ticks.
_TICKS_PER_SECOND = 10_000_000
TAKE = "take.mp3"
TAKE_DATA = "take.json"


def expressive_model(model: str) -> bool:
    """Models that follow audio tags and have no speed setting (Eleven v3, v4…)."""
    return model.startswith(("eleven_v3", "eleven_v4"))


@dataclass
class Alignment:
    characters: list[str]
    starts: list[float]
    ends: list[float]

    def scaled(self, factor: float) -> Alignment:
        return Alignment(self.characters, [t / factor for t in self.starts], [t / factor for t in self.ends])


def compose_take(texts: list[str], direction: str = "", beats: list[str | None] | None = None) -> str:
    """Text of the single take: the direction tag, then one scene per line.

    ``beats`` (one per scene) only rebuilds the text of a take made with the removed ``voice.beat_pauses`` option
    (#452), where a blank line replaced the line break at each change of beat: see :meth:`VoiceGenerator.take_matches`.
    """
    stripped = [text.strip() for text in texts]
    body = ""
    for i, text in enumerate(stripped):
        body += text
        if i + 1 < len(stripped):
            changes = beats is not None and bool(beats[i]) and bool(beats[i + 1]) and beats[i] != beats[i + 1]
            body += "\n\n" if changes else "\n"
    return f"{direction.strip()} {body}" if direction.strip() else body


def scene_beats(scenes: list[Any]) -> list[str | None]:
    """The beat of each scene of a ``script.json`` (None when absent or broken)."""
    return [str(s["beat"]) if isinstance(s, dict) and s.get("beat") else None for s in scenes]


def _without_tags(alignment: Alignment) -> Alignment:
    """Drop audio tags ("[whispering]") from character timings: they are not spoken words."""
    chars: list[str] = []
    starts: list[float] = []
    ends: list[float] = []
    depth = 0
    for char, start, end in zip(alignment.characters, alignment.starts, alignment.ends, strict=False):
        if char == "[":
            depth += 1
        elif char == "]" and depth:
            depth -= 1
            char = " "  # keeps the words around the tag apart
        if depth and char != " ":
            continue
        chars.append(" " if depth else char)
        starts.append(start)
        ends.append(end)
    return Alignment(chars, starts, ends)


def split_take(texts: list[str], alignment: Alignment | None, total: float, audio_path: str) -> list[SceneTiming]:
    """Cut the single take into scenes using the character timings.

    A scene starts halfway through the silence before its first word, so the
    image changes between two sentences rather than on a word. Without usable
    timings, the duration is shared out by text length.
    """
    positions: list[tuple[int, int]] = []
    if alignment is not None and alignment.characters:
        joined = "".join(alignment.characters)
        cursor = 0
        for text in texts:
            found = joined.find(text.strip(), cursor)
            if found < 0:
                positions = []
                break
            positions.append((found, found + len(text.strip())))
            cursor = found + len(text.strip())
    if alignment is None or not positions:
        logger.warning("Minutage de la prise inutilisable : durées des scènes estimées")
        weights = [len(t) + 1 for t in texts]
        scenes, start = [], 0.0
        for i, (text, weight) in enumerate(zip(texts, weights, strict=False)):
            duration = total * weight / sum(weights)
            scenes.append(
                SceneTiming(
                    index=i,
                    text=text,
                    audio_path=audio_path,
                    start=start,
                    duration=duration,
                    words=estimate_words(text, start, duration),
                )
            )
            start += duration
        return scenes

    bounds = [0.0]
    for (_, prev_end), (next_start, _) in pairwise(positions):
        bounds.append((alignment.ends[prev_end - 1] + alignment.starts[next_start]) / 2)
    bounds.append(max(total, bounds[-1]))
    scenes = []
    for i, (text, (first, last)) in enumerate(zip(texts, positions, strict=False)):
        part = _without_tags(
            Alignment(alignment.characters[first:last], alignment.starts[first:last], alignment.ends[first:last])
        )
        words = words_from_characters(part.characters, part.starts, part.ends)
        scenes.append(
            SceneTiming(
                index=i,
                text=text,
                audio_path=audio_path,
                start=bounds[i],
                duration=bounds[i + 1] - bounds[i],
                words=words,
            )
        )
    return scenes


class VoiceGenerator:
    """Generate the voice-over and record its timings."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(
        self,
        texts: list[str],
        scenes_dir: Path,
        output_path: Path,
        force: set[int] | None = None,
        beats: list[str | None] | None = None,
    ) -> Timeline:
        """Voice ``texts`` into ``output_path`` and return the timings of every scene and word.

        Audio whose text and voice settings did not change is reused (no new
        ElevenLabs characters spent), unless ``force`` is not empty. With
        ElevenLabs, any change or forced scene redoes the whole take, so the
        voice stays continuous. If ElevenLabs fails, edge-tts is used for the
        whole voice-over.
        """
        force = force or set()
        scenes_dir.mkdir(parents=True, exist_ok=True)
        if self.settings.use_elevenlabs:
            if self.settings.elevenlabs_api_key:
                try:
                    timeline = self._single_take(texts, scenes_dir, output_path, bool(force), beats)
                    logger.info(f"Voix ElevenLabs ({self.settings.voice.elevenlabs_model}, {timeline.duration:.1f}s)")
                    return timeline
                except Exception as e:
                    logger.warning(f"ElevenLabs a échoué, voix edge-tts utilisée pour toute la vidéo : {e}")
            else:
                logger.warning(f"{missing_setting('ELEVENLABS_API_KEY')} : voix edge-tts utilisée")

        # A fallback voice has no take key: an older one would make the states compare the wrong voice (#313).
        (scenes_dir / TAKE_DATA).unlink(missing_ok=True)
        clips = self._generate_all(texts, scenes_dir, force)
        timeline = self._build_timeline(texts, clips)
        self._join(clips, output_path)
        logger.info(f"Voix edge-tts ({timeline.duration:.1f}s) : {output_path}")
        return timeline

    # --------------------------------------------------------------- ElevenLabs

    @property
    def direction(self) -> str:
        """Delivery direction, sent only to models that understand audio tags."""
        voice = self.settings.voice
        return voice.direction if expressive_model(voice.elevenlabs_model) else ""

    def take_text(self, texts: list[str]) -> str:
        """The text sent as one take."""
        return compose_take(texts, self.direction)

    def take_matches(self, key: object, texts: list[str], beats: list[str | None] | None = None) -> bool:
        """Whether the cached take ``key`` reads ``texts`` with the voice settings of today.

        A take made with the removed ``voice.beat_pauses`` option (#452) has its own key: it is still recognised, so
        a video made with it keeps its voice and never pays for another one.
        """
        if key == self._take_key(self.take_text(texts)):
            return True
        paused = compose_take(texts, self.direction, beats)
        return key == self._take_key(paused, "beat_pauses")

    def _take_key(self, text: str, *legacy: str) -> str:
        voice = self.settings.voice
        params = [
            self.settings.elevenlabs_voice_id,
            voice.elevenlabs_model,
            voice.language,
            voice.stability,
            voice.similarity_boost,
            voice.speed,
        ]
        params.extend(legacy)
        raw = json.dumps(["elevenlabs-take", params, text], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _single_take(
        self, texts: list[str], scenes_dir: Path, output_path: Path, force: bool, beats: list[str | None] | None = None
    ) -> Timeline:
        audio = scenes_dir / TAKE
        data_path = scenes_dir / TAKE_DATA
        alignment: Alignment | None = None
        cached = json.loads(data_path.read_text(encoding="utf-8")) if data_path.exists() else {}
        # A silent correction (#302) keeps the take read from the earlier text.
        heard = heard_texts(cached, texts)
        reused = not force and audio.exists() and self.take_matches(cached.get("key"), heard, beats)
        if not reused:
            heard = texts
        text = self.take_text(heard)
        key = self._take_key(text)
        if reused:
            logger.info("Voix inchangée : prise ElevenLabs réutilisée")
            if cached.get("characters"):
                alignment = Alignment(cached["characters"], cached["starts"], cached["ends"])
        else:
            if force:
                logger.info("Régénération de la voix : toute la prise est refaite (intonation continue)")
            events.progress("voice", f"Prise ElevenLabs en cours ({len(texts)} scènes en une seule prise)")
            audio_bytes, alignment = self.synthesize(text, self.settings.elevenlabs_voice_id)
            alignment = self._write_take(audio_bytes, alignment, audio)
            data: dict[str, Any] = {"key": key, "model": self.settings.voice.elevenlabs_model}
            if alignment is not None:
                data |= {"characters": alignment.characters, "starts": alignment.starts, "ends": alignment.ends}
            data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        shutil.copyfile(audio, output_path)
        scenes = split_take(heard, alignment, probe_duration(audio), str(audio))
        for scene, current in zip(scenes, texts, strict=True):
            if scene.text != current:
                scene.words, scene.text = retext(scene.words, current), current
        for scene in scenes:
            events.scene("voice", scene.index, "reused" if reused else "done", detail="elevenlabs")
        return Timeline(voice_engine="elevenlabs", scenes=scenes)

    def _write_take(self, audio_bytes: bytes, alignment: Alignment | None, audio: Path) -> Alignment | None:
        """Save the take, sped up with ffmpeg when the model has no speed setting."""
        speed = self.settings.voice.speed
        if not expressive_model(self.settings.voice.elevenlabs_model) or abs(speed - 1.0) < 0.01:
            audio.write_bytes(audio_bytes)
            return alignment
        raw = audio.with_name("take_raw.mp3")
        raw.write_bytes(audio_bytes)
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-y",
                "-i",
                str(raw),
                "-filter:a",
                f"atempo={speed}",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(audio),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        raw.unlink()
        return alignment.scaled(speed) if alignment else None

    def request_options(self, text: str, voice_id: str) -> dict[str, Any]:
        """Arguments of ``convert_with_timestamps`` for the configured model."""
        from elevenlabs import VoiceSettings

        voice = self.settings.voice
        settings: dict[str, Any] = {"stability": voice.stability, "similarity_boost": voice.similarity_boost}
        if not expressive_model(voice.elevenlabs_model):
            settings["speed"] = voice.speed  # v3/v4 have no speed setting (applied with ffmpeg instead)
        options: dict[str, Any] = {
            "voice_id": voice_id,
            "text": text,
            "model_id": voice.elevenlabs_model,
            "output_format": "mp3_44100_128",
            "voice_settings": VoiceSettings(**settings),
        }
        if not voice.elevenlabs_model.startswith("eleven_multilingual_v2"):
            options["language_code"] = voice.language  # forces French pronunciation and number reading
        return options

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
    def synthesize(self, text: str, voice_id: str) -> tuple[bytes, Alignment | None]:
        """One ElevenLabs request: audio and character timings."""
        from elevenlabs.client import ElevenLabs

        client = ElevenLabs(api_key=self.settings.elevenlabs_api_key)
        # Raw response: the billed characters are only in the HTTP headers, not in the JSON.
        raw = client.text_to_speech.with_raw_response.convert_with_timestamps(**self.request_options(text, voice_id))
        response = raw.data
        costs.record_elevenlabs(self.settings, self.settings.voice.elevenlabs_model, dict(raw.headers), text)
        audio = base64.b64decode(response.audio_base_64)
        timing = response.alignment
        if timing is None:
            return audio, None
        return audio, Alignment(
            list(timing.characters),
            list(timing.character_start_times_seconds),
            list(timing.character_end_times_seconds),
        )

    # ----------------------------------------------------------------- edge-tts

    def _generate_all(self, texts: list[str], scenes_dir: Path, force: set[int]) -> list[tuple[Path, list[WordTiming]]]:
        clips = []
        reused = 0
        for i, text in enumerate(texts):
            path = scenes_dir / f"scene_{i:02d}.mp3"
            sidecar = path.with_suffix(".json")
            key = self._cache_key(text)
            if i not in force and path.exists() and sidecar.exists():
                cached = json.loads(sidecar.read_text(encoding="utf-8"))
                if cached.get("key") == key:
                    clips.append((path, [WordTiming.model_validate(w) for w in cached["words"]]))
                    reused += 1
                    events.scene("voice", i, "reused", detail="edge-tts")
                    continue
            events.scene("voice", i, "started", detail="edge-tts")
            words = self._edge_tts(text, path)
            sidecar.write_text(
                json.dumps(
                    {"key": key, "engine": "edge-tts", "words": [w.model_dump() for w in words]}, ensure_ascii=False
                ),
                encoding="utf-8",
            )
            clips.append((path, words))
            events.scene("voice", i, "done", detail="edge-tts")
        logger.info(f"Voix edge-tts : {len(texts) - reused} scènes générées, {reused} réutilisées")
        return clips

    def _cache_key(self, text: str) -> str:
        """Identify an edge-tts clip by its text and every setting that changes the audio."""
        voice = self.settings.voice
        raw = json.dumps(["edge-tts", [voice.fallback_voice, voice.speed], text], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _build_timeline(self, texts: list[str], clips: list[tuple[Path, list[WordTiming]]]) -> Timeline:
        pause = self.settings.voice.scene_pause
        scenes = []
        start = 0.0
        for i, (text, (path, words)) in enumerate(zip(texts, clips, strict=False)):
            duration = probe_duration(path) + pause
            if words:
                absolute = [WordTiming(text=w.text, start=start + w.start, end=start + w.end) for w in words]
            else:
                logger.warning(f"Pas de timings de mots pour la scène {i} : estimation")
                absolute = estimate_words(text, start, duration - pause)
            scenes.append(
                SceneTiming(index=i, text=text, audio_path=str(path), start=start, duration=duration, words=absolute)
            )
            start += duration
        return Timeline(voice_engine="edge-tts", scenes=scenes)

    def _join(self, clips: list[tuple[Path, list[WordTiming]]], output_path: Path) -> None:
        """Concatenate scene clips, each followed by ``scene_pause`` seconds of silence."""
        pause = self.settings.voice.scene_pause
        cmd = [ffmpeg(), "-v", "error", "-y"]
        for path, _ in clips:
            cmd += ["-i", str(path)]
        n = len(clips)
        pads = ";".join(
            f"[{i}:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur={pause}[a{i}]" for i in range(n)
        )
        inputs = "".join(f"[a{i}]" for i in range(n))
        graph = f"{pads};{inputs}concat=n={n}:v=0:a=1[out]"
        cmd += ["-filter_complex", graph, "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(output_path)]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
    def _edge_tts(self, text: str, output_path: Path) -> list[WordTiming]:
        import edge_tts

        async def _run() -> list[WordTiming]:
            rate = f"{round((self.settings.voice.speed - 1) * 100):+d}%"
            communicate = edge_tts.Communicate(
                text, self.settings.voice.fallback_voice, rate=rate, boundary="WordBoundary"
            )
            words: list[WordTiming] = []
            with output_path.open("wb") as audio:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        start = chunk["offset"] / _TICKS_PER_SECOND
                        end = start + chunk["duration"] / _TICKS_PER_SECOND
                        words.append(WordTiming(text=chunk["text"], start=start, end=end))
            return words

        return asyncio.run(_run())
