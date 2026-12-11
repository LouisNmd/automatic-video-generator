"""What ``stats.json`` holds, and how it is read and written."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..motion_writer import write_json_atomic

STATS_FILE = "stats.json"
#: The measured platforms (TikTok is not: see the package docstring).
PLATFORMS = ("youtube", "instagram")

YOUTUBE_METRICS = (
    "views",
    "engagedViews",
    "averageViewDuration",
    "averageViewPercentage",
    "likes",
    "shares",
    "subscribersGained",
)
INSTAGRAM_METRICS = (
    "views",
    "reach",
    "ig_reels_avg_watch_time",
    "reels_skip_rate",
    "likes",
    "comments",
    "shares",
    "saved",
)
METRICS = {"youtube": YOUTUBE_METRICS, "instagram": INSTAGRAM_METRICS}

Status = Literal["not_fetched", "ok", "disconnected", "expired", "pro_required", "ambiguous", "not_found", "error"]


class Candidate(BaseModel):
    """A recent video of the channel that might be the one of the run."""

    id: str
    title: str = ""
    published_at: str = ""
    url: str = ""


class PlatformStats(BaseModel):
    """The last reading for one platform."""

    status: Status = "not_fetched"
    #: French sentence for what the status means (what to do next), empty when all is well.
    message: str = ""
    video_id: str = ""
    url: str = ""
    #: True when the user picked the video in the list (it is then never searched again).
    chosen: bool = False
    #: ISO time of the last reading. A metric the platform did not give stays None (« indisponible »).
    fetched_at: str = ""
    metrics: dict[str, float | None] = Field(default_factory=dict)
    #: Live numbers from the YouTube Data API (views, likes, comments), available at once, whatever Analytics has yet.
    live: dict[str, float | None] = Field(default_factory=dict)
    #: ISO time of the live reading.
    live_fetched_at: str = ""
    #: Why a number is missing, by name (``live`` ones are prefixed ``live_``): a French sentence each.
    missing: dict[str, str] = Field(default_factory=dict)
    #: Why the retention curve is empty (when it is).
    retention_note: str = ""
    #: Retention curve ``[[elapsed share, watching share], …]`` when YouTube gave one (a single try, #104).
    retention: list[list[float]] = Field(default_factory=list)
    #: Videos to choose from when the search found none or several.
    candidates: list[Candidate] = Field(default_factory=list)


class RunStats(BaseModel):
    platforms: dict[str, PlatformStats] = Field(default_factory=dict)

    @classmethod
    def load(cls, run_dir: Path) -> RunStats:
        """Tolerant: a missing or hand-broken file means « nothing read yet »."""
        try:
            return cls.model_validate(json.loads((run_dir / STATS_FILE).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / STATS_FILE, self.model_dump())
