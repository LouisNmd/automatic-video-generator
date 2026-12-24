"""The fallback voice (Microsoft's, free, no key): one text read to an MP3, with the time of each word."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tenacity import retry, stop_after_attempt, wait_exponential

# edge-tts reports offsets in 100-nanosecond ticks.
_TICKS_PER_SECOND = 10_000_000


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
def speak(text: str, voice: str, rate: str, output_path: Path) -> list[tuple[str, float, float]]:
    """Write ``text`` read by ``voice`` to ``output_path``; return ``(word, start, end)`` in seconds."""
    # Late: a heavy SDK.
    import edge_tts

    async def _run() -> list[tuple[str, float, float]]:
        communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        words: list[tuple[str, float, float]] = []
        with output_path.open("wb") as audio:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / _TICKS_PER_SECOND
                    words.append((chunk["text"], start, start + chunk["duration"] / _TICKS_PER_SECOND))
        return words

    return asyncio.run(_run())
