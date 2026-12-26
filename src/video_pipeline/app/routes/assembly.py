"""The choices of the edit."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel

from ...core import run_files
from ...core import run_state as rs
from ...core.assembly_options import MAX_SPEED, SPEED_CHOICES, AssemblyOptions
from ...core.timeline import Timeline
from ...engines.montage.captions import reading_speed
from ...engines.sound.music import (
    resolve_music,
)
from ...engines.voice.pauses import made_at_speed, speed_factor
from ...workflow import assembly_choice
from ...workflow.assembly_choice import AssemblyChoice
from ..context import (
    Api,
    answers,
)


class AssemblyView(BaseModel):
    """The choices of the Montage stage for a video, and what they start from."""

    #: Music of this video: None = the default one, ``"none"`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: What plays when this video does not choose (``"none"`` or a track id), to highlight it in the list.
    music_default: str = "none"
    scenes: int = 0
    #: Pauses between scenes (#498): ``none``, ``light``, ``normal`` or ``long``.
    pauses: str = "none"
    #: Length of the voice as it is now, and the part of it that is added pauses; None without a voice.
    duration_seconds: float | None = None
    pause_seconds: float = 0.0
    #: Reading speed of this video (#530), the ones offered, and the speed its voice was made at (1 except a voice
    #: paid before #530). Speed applies on top of it, never past 1.2 in all.
    speed: float = 1.0
    speed_choices: list[float] = []
    voice_speed: float = 1.0
    #: Caption groups read too fast at this speed (0 when the warning is off).
    fast_groups: int = 0


def _assembly_view(api: Api, run_dir: Path) -> AssemblyView:
    options = AssemblyOptions.load(run_dir)
    settings = api.settings()
    made_at = made_at_speed(run_dir, settings)
    speed = speed_factor(options.speed, made_at)
    offered = {c for c in SPEED_CHOICES if c <= 1.0 or made_at * c <= MAX_SPEED + 1e-9} | {speed}
    try:
        scenes = run_files.read_script(run_dir).get("scenes") or []
    except ValueError:
        scenes = []
    try:
        timeline: Timeline | None = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError):
        timeline = None
    return AssemblyView(
        speed=speed,
        speed_choices=sorted(offered),
        voice_speed=made_at,
        fast_groups=sum(i.count for i in reading_speed(timeline, settings.captions)) if timeline else 0,
        pauses=options.pauses or "none",
        duration_seconds=round(timeline.duration, 2) if timeline else None,
        pause_seconds=round(sum(s.pause for s in timeline.scenes), 2) if timeline else 0.0,
        music=options.music,
        music_default=resolve_music(settings, None).id,
        scenes=len(scenes),
    )


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs/{run}/assembly", response_model=AssemblyView)
    def get_assembly(run: str) -> AssemblyView:
        return _assembly_view(api, api.run_dir(run))

    @app.put("/api/runs/{run}/assembly", response_model=AssemblyView)
    def set_assembly(run: str, body: AssemblyChoice) -> AssemblyView:
        """Store the choices of the edit (music, pauses, speed). Free: nothing is made, the next « Assembler »
        applies them, and the stage Montage becomes « to redo »."""
        run_dir = api.editable(run)
        with answers():
            assembly_choice.store(run_dir, api.settings(), body)
        return _assembly_view(api, run_dir)
