"""The choices of the Montage stage (``assembly.json``), read by many modules."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from . import run_state as rs
from .files import write_json_atomic

CAMERA_MOVES = ("in", "out", "left", "right", "none")
PAUSE_LEVELS = ("none", "light", "normal", "long")


class AssemblyOptions(BaseModel):
    """The choices made for one video in the Montage stage (``assembly.json``); absent = the defaults."""

    #: Scenes (0-based) that start with a white flash. Empty = no flash.
    flash_scenes: list[int] = Field(default_factory=list)
    #: Background music: None = the default one, ``"none"`` / ``""`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: Camera move of a still scene (index → ``in``, ``out``, ``left``, ``right`` or ``none``); None or a scene
    #: that is absent = the automatic alternation of ``assembler.ken_burns_moves`` (#161). Hidden from the edit
    #: fingerprint while empty.
    camera_moves: dict[int, str] | None = None
    #: Depth of a 2D scene (index → ``soft``, ``strong`` or ``flat``); absent = ``assembler.motion2d_depth`` (#422).
    depth_choices: dict[int, str] | None = None
    #: Scenes (0-based) that slide in over the last frame of the one before (#306); None = no transition. Hidden
    #: from the edit fingerprint while empty.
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
