"""The choices of the Montage stage: writing them."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from ..core import run_files
from ..core.assembly_options import MAX_SPEED, PAUSE_LEVELS, AssemblyOptions
from ..core.config import Settings
from ..core.run_lock import run_lock
from ..core.run_state import CAPTIONS, TIMELINE
from ..core.timeline import Timeline
from ..engines.montage.captions import CaptionsGenerator
from ..engines.voice.pauses import apply_pauses


class AssemblyChoice(BaseModel):
    #: Absent = the music choice is left as it is.
    music: str | None = None
    #: Absent = left as it is; else the pauses between scenes (#498).
    pauses: str | None = None
    #: Absent = left as it is; else the reading speed applied to the voice (#530).
    speed: float | None = None


def _check(body: AssemblyChoice) -> None:
    if body.pauses is not None and body.pauses not in PAUSE_LEVELS:
        raise ValueError(f"Pauses inconnues : {body.pauses} (choix : {', '.join(PAUSE_LEVELS)}).")
    if body.speed is not None and not 0.7 <= body.speed <= MAX_SPEED:
        raise ValueError(f"Vitesse de lecture hors limites : {body.speed:g} (de 0,7 à 1,2).")


def store(run_dir: Path, settings: Settings, body: AssemblyChoice) -> None:
    """Keep the choices (free): the next « Assembler » applies them. The speed and the pauses change the voice and
    its timings at once, so that they are heard in the preview.

    Raises:
        ValueError: unknown pauses or speed; nothing is written.
    """
    _check(body)
    with run_lock(run_dir, "assembly"):
        # Read under the lock: a field the request does not mention keeps its value, the old ones included.
        previous = AssemblyOptions.load(run_dir)
        previous.model_copy(update={name: getattr(body, name) for name in body.model_fields_set}).save(run_dir)
        if body.model_fields_set & {"pauses", "speed"} and apply_pauses(run_dir, settings):
            captions = run_dir / CAPTIONS
            if captions.exists():
                CaptionsGenerator(settings).generate(
                    Timeline.load(run_dir / TIMELINE), captions, run_files.read_script(run_dir).get("scenes") or []
                )
