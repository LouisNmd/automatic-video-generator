"""``auto.json``: where an all-in-one run is, what it cost and what to look at again (#527)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..core import costs
from ..core.files import read_model, write_json_atomic

AUTO_FILE = "auto.json"


class ReviewItem(BaseModel):
    """One thing Louis should look at before publishing."""

    step: str
    #: Scene index from 0, None when it is about the whole video.
    scene: int | None = None
    text: str
    cause: str


class AutoState(BaseModel):
    #: ``running`` also stays after a crash or a kill: running again picks up from what the run holds.
    state: Literal["running", "done", "stopped"] = "running"
    step: str = ""
    step_label: str = ""
    step_number: int = 0
    steps: int = 0
    started_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    #: Quote of the whole chain, what was already spent by earlier starts of it included.
    quote_low: float = 0.0
    quote_high: float = 0.0
    #: What the video had cost before the chain first started.
    base_usd: float = 0.0
    spent_usd: float = 0.0
    over_budget: bool = False
    review: list[ReviewItem] = Field(default_factory=list)
    stop_step: str = ""
    stop_reason: str = ""

    def add(self, step: str, text: str, cause: str, scene: int | None = None) -> None:
        item = ReviewItem(step=step, scene=scene, text=text, cause=cause)
        if item not in self.review:
            self.review.append(item)

    def spend(self, run_dir: Path) -> None:
        """Read the real cost so far. Going over the quote never stops anything: retries are finite."""
        self.spent_usd = round(total_cost(run_dir) - self.base_usd, 4)
        self.over_budget = self.spent_usd > self.quote_high

    @classmethod
    def load(cls, run_dir: Path) -> AutoState | None:
        return read_model(run_dir / AUTO_FILE, cls)

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / AUTO_FILE, self.model_dump())


def total_cost(run_dir: Path) -> float:
    return sum(entry.usd for entry in costs.load_entries(run_dir / costs.COSTS))
