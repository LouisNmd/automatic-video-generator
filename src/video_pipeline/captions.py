"""Captions generator: Whisper → ASS kinetic style (with fallback)."""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from .config import Settings


class CaptionsGenerator:
    """Generate kinetic ASS subtitles from audio."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(self, audio_path: Path, output_path: Path, script_text: str | None = None) -> Path:
        """Transcribe with faster-whisper if available, else fallback to simple timed captions."""
        try:
            from faster_whisper import WhisperModel  # type: ignore
            logger.info("Generating captions with faster-whisper")
            model = WhisperModel("small", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(audio_path), language="fr", word_timestamps=True)
            ass_content = self._build_ass_from_whisper(segments)
        except ImportError:
            logger.warning("faster-whisper not installed — using fallback timed captions from script")
            ass_content = self._build_fallback_ass(script_text or "")
        except Exception as e:
            logger.warning(f"Whisper failed ({e}) — using fallback timed captions")
            ass_content = self._build_fallback_ass(script_text or "")

        output_path.write_text(ass_content, encoding="utf-8")
        logger.info(f"Captions saved to {output_path}")
        return output_path

    def _build_ass_from_whisper(self, segments) -> str:
        header = self._ass_header()
        events = []
        for segment in segments:
            if not hasattr(segment, "words") or not segment.words:
                continue
            for word in segment.words:
                start = self._format_time(word.start)
                end = self._format_time(word.end)
                text = word.word.strip().upper()
                events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")
        return header + "\n".join(events)

    def _build_fallback_ass(self, text: str) -> str:
        """Simple word-by-word captions with estimated timing (no Whisper)."""
        header = self._ass_header()
        words = text.split()
        if not words:
            words = ["..."]
        # Rough estimate: ~2.5 words per second
        duration_per_word = 0.4
        events = []
        t = 0.0
        for word in words:
            start = self._format_time(t)
            end = self._format_time(t + duration_per_word)
            events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{word.upper()}")
            t += duration_per_word
        return header + "\n".join(events)

    @staticmethod
    def _ass_header() -> str:
        return """[Script Info]
Title: Kinetic Captions
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Montserrat,72,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,2,50,50,200,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    @staticmethod
    def _format_time(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = seconds % 60
        return f"{h}:{m:02d}:{s:05.2f}"
