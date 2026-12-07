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

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8))
    def generate(self, text: str, output_path: Path) -> Path:
        """Generate voice-over. Tries ElevenLabs first if enabled, else edge-tts."""
        logger.info("Generating voice-over")
        if self.settings.use_elevenlabs and self.settings.elevenlabs_api_key:
            try:
                return self._generate_elevenlabs(text, output_path)
            except Exception as e:
                logger.warning(f"ElevenLabs failed, falling back to edge-tts: {e}")

        return self._generate_edge_tts(text, output_path)

    def _generate_elevenlabs(self, text: str, output_path: Path) -> Path:
        from elevenlabs import generate, set_api_key

        set_api_key(self.settings.elevenlabs_api_key)
        audio = generate(
            text=text,
            voice=self.settings.elevenlabs_voice_id,
            model="eleven_multilingual_v2",
        )
        output_path.write_bytes(audio)
        logger.info(f"ElevenLabs voice saved to {output_path}")
        return output_path

    def _generate_edge_tts(self, text: str, output_path: Path) -> Path:
        import edge_tts

        async def _run() -> None:
            communicate = edge_tts.Communicate(text, self.settings.voice.fallback_voice)
            await communicate.save(str(output_path))

        asyncio.run(_run())
        logger.info(f"edge-tts voice saved to {output_path}")
        return output_path
