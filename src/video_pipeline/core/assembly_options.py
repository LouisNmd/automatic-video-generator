"""The choices of the Montage stage (``assembly.json``), read by many modules.

The flashes, camera moves, depths and slides belonged to the montage removed by #517. An older file keeps them: they
are read, saved back as they were and counted in the fingerprints, and they change nothing in the video.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from . import run_state as rs
from .files import write_json_atomic

PAUSE_LEVELS = ("none", "light", "normal", "long")


class AssemblyOptions(BaseModel):
    """The choices made for one video in the Montage stage (``assembly.json``); absent = the defaults."""

    #: Old choice, without effect.
    flash_scenes: list[int] = Field(default_factory=list)
    #: Background music: None = the default one, ``"none"`` / ``""`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: Old choices, without effect; hidden from the edit fingerprint while empty.
    camera_moves: dict[int, str] | None = None
    depth_choices: dict[int, str] | None = None
    transition_scenes: list[int] | None = None

    #: Pauses between scenes (#498): ``none``, ``light``, ``normal`` or ``long``. Absent (an older video) = none.
    #: Hidden from the edit fingerprint while absent.
    pauses: str | None = None

    @classmethod
    def load(cls, run_dir: Path) -> AssemblyOptions:
        """Tolerant: a missing or hand-broken file means « defaults »."""
        try:
            return cls.model_validate(json.loads((run_dir / rs.ASSEMBLY).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, run_dir: Path) -> None:
        # ``pauses`` is only written once it exists, so that an older file stays byte for byte what it was.
        write_json_atomic(run_dir / rs.ASSEMBLY, self.model_dump(exclude={"pauses"} if self.pauses is None else None))
