"""The folder of a new video, before anything is generated."""

from __future__ import annotations

from pathlib import Path

from ..core import events
from ..core.assembly_options import AssemblyOptions
from ..core.config import Settings, check_duration
from ..core.run_lock import run_lock
from ..core.run_state import RunState, create_run_directory


def create(
    settings: Settings,
    topic: str,
    brief: str = "",
    duration: tuple[int, int] | None = None,
    title: str = "",
    angle: str = "",
    context: str = "",
    emotion: str = "",
) -> Path:
    """Create the run folder with its manifest and the choices a new video starts with."""
    if duration is not None:
        duration = check_duration(*duration)
    run_dir = create_run_directory(settings.output_dir, title or topic)
    with run_lock(run_dir, "generate"):
        RunState(
            topic=topic,
            brief=brief,
            target_duration=duration,
            title=title,
            angle=angle,
            context=context,
            emotion=emotion,
        ).save(run_dir)
        # A new video takes the general pauses (#498) and reading speed (#530).
        speed = settings.voice.speed
        chosen = None if speed == 1.0 else speed
        AssemblyOptions(pauses=settings.pauses.default, speed=chosen).save(run_dir)
        events.emit("run", run=run_dir.name, path=str(run_dir), topic=topic)
    return run_dir
