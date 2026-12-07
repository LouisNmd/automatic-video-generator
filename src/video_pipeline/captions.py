"""Captions generator: Whisper → ASS kinetic style."""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from .config import Settings


class CaptionsGenerator:
    """Generate kinetic ASS subtitles from audio."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(self, audio_path: Path, output_path: Path) -> Path:
        """Transcribe with faster-whisper and write ASS file."""
        logger.info("Generating captions with faster-whisper")
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise RuntimeError("faster-whisper not installed") from e

        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(audio_path), language="fr", word_timestamps=True)

        ass_content = self._build_ass(segments)
        output_path.write_text(ass_content, encoding="utf-8")
        logger.info(f"Captions saved to {output_path}")
        return output_path

    def _build_ass(self, segments) -> str:
        """Build a simple kinetic ASS file (word-by-word highlight)."""
        header = """[Script Info]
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
        events = []
        for segment in segments:
            if not hasattr(segment, "words") or not segment.words:
                continue
            for word in segment.words:
                start = self._format_time(word.start)
                end = self._format_time(word.end)
                text = word.word.strip().upper()
                # Simple kinetic: highlight current word
                events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

        return header + "\n".join(events)

    @staticmethod
    def _format_time(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = seconds % 60
        return f"{h}:{m:02d}:{s:05.2f}"
