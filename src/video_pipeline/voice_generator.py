"""Voice generator with ElevenLabs and edge-tts fallback."""

from __future__ import annotations

import asyncio
from pathlib import Path

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings


class VoiceGenerator:
    """Generate voice-over audio."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        #: Engine that produced the last audio file ("elevenlabs" or "edge-tts").
        self.engine_used: str | None = None

    def generate(self, text: str, output_path: Path) -> Path:
        """Generate voice-over. Tries ElevenLabs first if enabled, else edge-tts."""
        logger.info("Generating voice-over")
        if self.settings.use_elevenlabs:
            if not self.settings.elevenlabs_api_key:
                logger.warning("USE_ELEVENLABS=true mais ELEVENLABS_API_KEY est vide : voix edge-tts utilisée")
            else:
                try:
                    path = self._generate_elevenlabs(text, output_path)
                    self.engine_used = "elevenlabs"
                    return path
                except Exception as e:
                    logger.warning(f"ElevenLabs a échoué, repli sur edge-tts : {e}")

        path = self._generate_edge_tts(text, output_path)
        self.engine_used = "edge-tts"
        return path

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
    def _generate_elevenlabs(self, text: str, output_path: Path) -> Path:
        from elevenlabs import VoiceSettings
        from elevenlabs.client import ElevenLabs

        client = ElevenLabs(api_key=self.settings.elevenlabs_api_key)
        audio = client.text_to_speech.convert(
            voice_id=self.settings.elevenlabs_voice_id,
            text=text,
            model_id=self.settings.voice.elevenlabs_model,
            output_format="mp3_44100_128",
            voice_settings=VoiceSettings(
                stability=self.settings.voice.stability,
                similarity_boost=self.settings.voice.similarity_boost,
            ),
        )
        output_path.write_bytes(b"".join(audio))
        logger.info(f"ElevenLabs voice saved to {output_path}")
        return output_path

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
    def _generate_edge_tts(self, text: str, output_path: Path) -> Path:
        import edge_tts

        async def _run() -> None:
            communicate = edge_tts.Communicate(text, self.settings.voice.fallback_voice)
            await communicate.save(str(output_path))

        asyncio.run(_run())
        logger.info(f"edge-tts voice saved to {output_path}")
        return output_path
