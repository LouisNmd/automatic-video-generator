"""What is rendered and how: the effects of the scenes, the segments and their encoding."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from .files import read_model, write_json_atomic
from .timeline import Timeline


@dataclass(frozen=True)
class Background:
    """The background sound of one scene (#276): where it starts in the video and how long it is heard."""

    path: Path
    start: float
    length: float


SEGMENTS_DIR = "segments"


INDEX = "index.json"


#: Intermediate quality: high, as the segments are encoded once more by the final pass; ``veryfast`` keeps the
#: wait short for little gain on an intermediate file.
SEGMENT_CRF = 14


SEGMENT_PRESET = "veryfast"


class SegmentEntry(BaseModel):
    """A segment as it was drawn (``segments/index.json``); ``file`` is relative to the ``segments`` folder."""

    key: str
    frames: int
    fps: int
    file: str
    sha256: str
    #: What the 2D render had to say (« rien à animer »), and the state of the scene it was said about (#380).
    notes: list[str] = Field(default_factory=list)
    seen: str | None = None


class SegmentsIndex(BaseModel):
    scenes: dict[str, SegmentEntry] = Field(default_factory=dict)
    #: The joined segments with the captions burnt in (``segments/captioned.mp4``): redone only when a segment, the
    #: captions or the encoding changes, so a new music or sound only mixes the audio again (#163).
    captioned: SegmentEntry | None = None
    #: The scenes of the montage (#513), by scene; ``scenes`` holds the still segments it takes its pictures from.
    diagram: dict[str, SegmentEntry] = Field(default_factory=dict)
    #: The first and last pictures kept of the segments that move in the diagram (#514): file name → segment hash.
    ends: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def load(cls, folder: Path) -> SegmentsIndex:
        """Tolerant: a missing or broken file means « nothing rendered yet »."""
        return read_model(folder / INDEX, cls) or cls()

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        # Nothing is written for what was never made.
        unused = {name for name in ("diagram", "ends") if not getattr(self, name)}
        write_json_atomic(folder / INDEX, self.model_dump(exclude=unused))


@dataclass(frozen=True)
class Segment:
    index: int
    path: Path
    frames: int
    fps: int
    #: True when the cached file was kept (no FFmpeg call).
    reused: bool


def frame_counts(durations: list[float], fps: int) -> list[int]:
    """Frames of each scene from the cumulative bounds: the error never builds up (at most half a frame)."""
    bounds = [0]
    total = 0.0
    for duration in durations:
        total += duration
        bounds.append(round(total * fps))
    return [bounds[i + 1] - bounds[i] for i in range(len(durations))]


@dataclass
class RenderInputs:
    """What the video is made of, read from the run (no API, no network)."""

    timeline: Timeline
    visuals: list[Path | None]
    clips: list[Path | None]
    frames: list[int]
    fps: int

    @property
    def count(self) -> int:
        return len(self.timeline.scenes)
