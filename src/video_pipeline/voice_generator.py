"""Voice generator: one audio clip per scene, with word timings.

ElevenLabs (``convert_with_timestamps``) is used when enabled, edge-tts
(``WordBoundary`` events) otherwise or as a fallback. Both give the time of
every spoken word, so captions are synchronised without any transcription.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import subprocess
from pathlib import Path

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings
from .timeline import SceneTiming, Timeline, WordTiming, estimate_words, words_from_characters
from .utils import probe_duration

# edge-tts reports offsets in 100-nanosecond ticks.
_TICKS_PER_SECOND = 10_000_000


class VoiceGenerator:
    """Generate the voice-over scene by scene and record its timings."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        #: Engine that produced the last audio file ("elevenlabs" or "edge-tts").
        self.engine_used: str | None = None

    def generate(
        self, texts: list[str], scenes_dir: Path, output_path: Path, force: set[int] | None = None
    ) -> Timeline:
        """Generate one clip per scene, then join them into ``output_path``.

        A scene whose text and voice settings did not change since the last
        run is reused (no new ElevenLabs characters spent), unless its index
        is in ``force``.

        The same engine is used for every scene so the voice never changes
        mid-video: if ElevenLabs fails on any scene, all scenes are redone
        with edge-tts.
        """
        force = force or set()
        scenes_dir.mkdir(parents=True, exist_ok=True)
        engine = "edge-tts"
        if self.settings.use_elevenlabs:
            if self.settings.elevenlabs_api_key:
                engine = "elevenlabs"
            else:
                logger.warning("USE_ELEVENLABS=true mais ELEVENLABS_API_KEY est vide : voix edge-tts utilisée")

        try:
            clips = self._generate_all(engine, texts, scenes_dir, force)
        except Exception as e:
            if engine != "elevenlabs":
                raise
            logger.warning(f"ElevenLabs a échoué, toutes les scènes sont refaites avec edge-tts : {e}")
            engine = "edge-tts"
            clips = self._generate_all(engine, texts, scenes_dir, force)

        timeline = self._build_timeline(engine, texts, clips)
        self._join(clips, output_path)
        logger.info(f"Voice-over ({engine}, {timeline.duration:.1f}s) saved to {output_path}")
        return timeline

    def _generate_all(
        self, engine: str, texts: list[str], scenes_dir: Path, force: set[int]
    ) -> list[tuple[Path, list[WordTiming]]]:
        clips = []
        reused = 0
        for i, text in enumerate(texts):
            path = scenes_dir / f"scene_{i:02d}.mp3"
            sidecar = path.with_suffix(".json")
            key = self._cache_key(engine, text)
            if i not in force and path.exists() and sidecar.exists():
                cached = json.loads(sidecar.read_text(encoding="utf-8"))
                if cached.get("key") == key:
                    clips.append((path, [WordTiming.model_validate(w) for w in cached["words"]]))
                    reused += 1
                    continue

            if engine == "elevenlabs":
                previous_text = texts[i - 1] if i > 0 else None
                next_text = texts[i + 1] if i + 1 < len(texts) else None
                words = self._elevenlabs(text, path, previous_text, next_text)
            else:
                words = self._edge_tts(text, path)
            sidecar.write_text(
                json.dumps(
                    {"key": key, "engine": engine, "words": [w.model_dump() for w in words]}, ensure_ascii=False
                ),
                encoding="utf-8",
            )
            clips.append((path, words))
            logger.debug(f"Scene {i} voiced ({len(words)} words)")
        logger.info(f"Voice ({engine}): {len(texts) - reused} scènes générées, {reused} réutilisées")
        return clips

    def _cache_key(self, engine: str, text: str) -> str:
        """Identify a clip by its text and every setting that changes the audio."""
        voice = self.settings.voice
        if engine == "elevenlabs":
            params = [
                self.settings.elevenlabs_voice_id,
                voice.elevenlabs_model,
                voice.stability,
                voice.similarity_boost,
                voice.speed,
            ]
        else:
            params = [voice.fallback_voice, voice.speed]
        raw = json.dumps([engine, params, text], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _build_timeline(self, engine: str, texts: list[str], clips: list[tuple[Path, list[WordTiming]]]) -> Timeline:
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
        return Timeline(voice_engine=engine, scenes=scenes)

    def _join(self, clips: list[tuple[Path, list[WordTiming]]], output_path: Path) -> None:
        """Concatenate scene clips, each followed by ``scene_pause`` seconds of silence."""
        pause = self.settings.voice.scene_pause
        cmd = ["ffmpeg", "-v", "error", "-y"]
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
    def _elevenlabs(
        self, text: str, output_path: Path, previous_text: str | None, next_text: str | None
    ) -> list[WordTiming]:
        from elevenlabs import VoiceSettings
        from elevenlabs.client import ElevenLabs

        client = ElevenLabs(api_key=self.settings.elevenlabs_api_key)
        response = client.text_to_speech.convert_with_timestamps(
            voice_id=self.settings.elevenlabs_voice_id,
            text=text,
            model_id=self.settings.voice.elevenlabs_model,
            output_format="mp3_44100_128",
            previous_text=previous_text,
            next_text=next_text,
            voice_settings=VoiceSettings(
                stability=self.settings.voice.stability,
                similarity_boost=self.settings.voice.similarity_boost,
                speed=self.settings.voice.speed,
            ),
        )
        output_path.write_bytes(base64.b64decode(response.audio_base_64))
        alignment = response.alignment
        if alignment is None:
            return []
        return words_from_characters(
            alignment.characters,
            alignment.character_start_times_seconds,
            alignment.character_end_times_seconds,
        )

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
