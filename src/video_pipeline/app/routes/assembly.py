"""The choices of the edit."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel

from ...core import run_files
from ...core import run_state as rs
from ...core.assembly_options import AssemblyOptions
from ...core.local_models import models_available
from ...core.timeline import Timeline
from ...engines.montage.transitions import suggestions
from ...engines.sound.music import (
    resolve_music,
)
from ...workflow import assembly_choice
from ...workflow.assembly_choice import AssemblyChoice
from ..context import (
    Api,
    answers,
)


class AssemblyView(BaseModel):
    """The choices of the Montage stage for a video, and what they start from."""

    #: Scenes (0-based) that open with a white flash; empty by default.
    flash_scenes: list[int] = []
    #: Scenes (0-based) that slide in over the one before (#306), and the cuts proposed for it (change of part).
    transition_scenes: list[int] = []
    transition_suggestions: list[int] = []
    #: Music of this video: None = the default one, ``"none"`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: What plays when this video does not choose (``"none"`` or a track id), to highlight it in the list.
    music_default: str = "none"
    #: The first scene of the turn: the one proposed for the flash.
    turn_scene: int | None = None
    scenes: int = 0
    #: Camera move chosen by scene (``in``, ``out``, ``left``, ``right``, ``none``); None = automatic everywhere.
    camera_moves: dict[int, str] | None = None
    #: The move each scene really gets (chosen or automatic); ``none`` for a scene that has a clip (no Ken Burns).
    camera_effective: list[str] = []
    #: Depth chosen by 2D scene (``soft``, ``strong``, ``flat``); None = the general setting everywhere (#422).
    depth_choices: dict[int, str] | None = None
    #: The general setting, and whether the two models are there (without it every scene is flat).
    depth_default: str = "soft"
    depth_available: bool = False
    #: Pauses between scenes (#498): ``none``, ``light``, ``normal`` or ``long``.
    pauses: str = "none"
    #: Length of the voice as it is now, and the part of it that is added pauses; None without a voice.
    duration_seconds: float | None = None
    pause_seconds: float = 0.0
    #: French warnings about the choices (e.g. flashes removed to stay under 3 per second).
    warnings: list[str] = []


def _assembly_view(api: Api, run_dir: Path) -> AssemblyView:
    options = AssemblyOptions.load(run_dir)
    try:
        scenes = run_files.read_script(run_dir).get("scenes") or []
    except ValueError:
        scenes = []
    try:
        timeline: Timeline | None = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError):
        timeline = None
    turn = next((i for i, s in enumerate(scenes) if isinstance(s, dict) and s.get("beat") == "turn"), None)
    return AssemblyView(
        pauses=options.pauses or "none",
        duration_seconds=round(timeline.duration, 2) if timeline else None,
        pause_seconds=round(sum(s.pause for s in timeline.scenes), 2) if timeline else 0.0,
        warnings=assembly_choice.warnings_of(run_dir, api.settings(), options),
        flash_scenes=options.flash_scenes,
        transition_scenes=options.transition_scenes or [],
        transition_suggestions=suggestions([s.get("beat") if isinstance(s, dict) else None for s in scenes]),
        music=options.music,
        music_default=resolve_music(api.settings(), None).id,
        turn_scene=turn,
        scenes=len(scenes),
        camera_moves=options.camera_moves or None,
        camera_effective=assembly_choice.camera_effective(run_dir, api.settings(), options, len(scenes)),
        depth_choices=options.depth_choices or None,
        depth_default=api.settings().assembler.motion2d_depth,
        depth_available=models_available(),
    )


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs/{run}/assembly", response_model=AssemblyView)
    def get_assembly(run: str) -> AssemblyView:
        return _assembly_view(api, api.run_dir(run))

    @app.put("/api/runs/{run}/assembly", response_model=AssemblyView)
    def set_assembly(run: str, body: AssemblyChoice) -> AssemblyView:
        """Store the choices of the edit (flash scenes, music, camera). Free: nothing is made, the next « Assembler »
        applies them, and the stage Montage becomes « to redo »."""
        run_dir = api.editable(run)
        with answers():
            assembly_choice.store(run_dir, api.settings(), body)
        return _assembly_view(api, run_dir)
