"""Timing data shared by the voice, captions and assembler steps."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field


class WordTiming(BaseModel):
    """One spoken word and when it is heard, in seconds."""

    text: str
    start: float
    end: float


class SceneTiming(BaseModel):
    """Where one scene sits in the final voice-over."""

    index: int
    text: str
    audio_path: str
    start: float
    duration: float
    #: Word timings, relative to the start of the whole voice-over.
    words: list[WordTiming] = Field(default_factory=list)

    @property
    def end(self) -> float:
        return self.start + self.duration


class Timeline(BaseModel):
    """Real timings of every scene, written to ``timeline.json``."""

    voice_engine: str
    scenes: list[SceneTiming]

    @property
    def duration(self) -> float:
        return sum(scene.duration for scene in self.scenes)

    @property
    def words(self) -> list[WordTiming]:
        return [word for scene in self.scenes for word in scene.words]

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Timeline:
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))


def words_from_characters(
    characters: list[str], starts: list[float], ends: list[float], offset: float = 0.0
) -> list[WordTiming]:
    """Group character-level timings (as returned by ElevenLabs) into words."""
    words: list[WordTiming] = []
    current = ""
    word_start = 0.0
    word_end = 0.0
    for char, start, end in zip(characters, starts, ends, strict=False):
        if char.isspace():
            if current:
                words.append(WordTiming(text=current, start=offset + word_start, end=offset + word_end))
                current = ""
            continue
        if not current:
            word_start = start
        current += char
        word_end = end
    if current:
        words.append(WordTiming(text=current, start=offset + word_start, end=offset + word_end))
    return words


def estimate_words(text: str, start: float, duration: float) -> list[WordTiming]:
    """Spread the words of ``text`` over ``duration`` when the TTS gave no timings."""
    tokens = text.split()
    if not tokens:
        return []
    weights = [len(token) + 1 for token in tokens]
    total = sum(weights)
    words: list[WordTiming] = []
    t = start
    for token, weight in zip(tokens, weights, strict=False):
        length = duration * weight / total
        words.append(WordTiming(text=token, start=t, end=t + length))
        t += length
    return words
