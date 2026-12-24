"""The background sounds of a run, as written in ambiance/index.json."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from . import run_state as rs
from .files import write_json_atomic


class Entry(BaseModel):
    """The background sound of one scene."""

    #: What the person typed last.
    texte: str = ""
    #: The text the current file was made from (empty without a file).
    texte_genere: str = ""
    anglais: str = ""
    #: False when the translation failed and the typed text was sent as it was.
    traduit: bool = True
    modele: str = ""
    secondes: float = 0.0
    cle: str = ""
    #: Relative to the run; never an absolute path.
    fichier: str = ""
    sha256: str = ""
    date: str = ""
    actif: bool = True
    #: Subscription of the ElevenLabs account when the sound was made (``free``: not usable commercially).
    compte: str = ""


class Index(BaseModel):
    scenes: dict[str, Entry] = Field(default_factory=dict)

    @classmethod
    def load(cls, run_dir: Path) -> Index:
        """Tolerant: a missing or hand-broken file means « no background sound »."""
        try:
            return cls.model_validate(json.loads((run_dir / rs.AMBIENCE).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, run_dir: Path) -> None:
        (run_dir / FOLDER).mkdir(parents=True, exist_ok=True)
        write_json_atomic(run_dir / rs.AMBIENCE, self.model_dump())


FOLDER = "ambiance"
