"""What the video is made of, read from a run, and the filter chain of a scene, for the render and the previews."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ...connectors.ffmpeg import probe_duration
from ...core import run_state as rs
from ...core.assembly_options import AssemblyOptions
from ...core.clip_index import clip_file
from ...core.config import Settings
from ...core.run_files import raw_scenes, scene_image
from ...core.segments import (
    RenderInputs,
    frame_counts,
)
from ...core.timeline import Timeline
from ..clips.generator import ClipGenerator
from .assembler import Assembler
from .effects import build_effects


def load_inputs(settings: Settings, run_dir: Path) -> RenderInputs:
    """Read the timeline, the images, the clips and the edit choices of a run, as the final assembly does.

    Raises:
        ValueError: with a French message when the run has no voice timeline yet.
    """
    try:
        timeline = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError) as e:
        raise ValueError("Pas encore de voix (timeline.json) : faites d'abord la voix.") from e
    count = len(timeline.scenes)
    visuals = [scene_image(run_dir / rs.VISUALS_DIR, i) for i in range(count)]
    clips: list[Path | None] = [None] * count
    if settings.clips.enabled and (run_dir / rs.CLIPS_DIR).is_dir():
        chosen = ClipGenerator._chosen(ClipGenerator.load_index(run_dir / rs.CLIPS_DIR), count, run_dir / rs.CLIPS_DIR)
        clips = [clip_file(run_dir / rs.CLIPS_DIR, i) if i in chosen else None for i in range(count)]
    options = AssemblyOptions.load(run_dir)
    effects = build_effects(
        settings,
        timeline,
        raw_scenes(run_dir),
        options,
    )
    fps = settings.assembler.fps
    return RenderInputs(
        timeline, visuals, clips, effects, frame_counts([s.duration for s in timeline.scenes], fps), fps
    )


def video_chain(
    assembler: Assembler, inputs: RenderInputs, index: int, probe: Callable[[Path], float] | None = None
) -> tuple[str, float | None]:
    """The video filter chain of scene ``index`` (the very one of the final pass) and its clip length, if any."""
    duration = inputs.frames[index] / inputs.fps
    fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
    clip = inputs.clips[index]
    if clip is not None:
        clip_duration = (probe or probe_duration)(clip)
        return assembler._clip_filter(duration, clip_duration, index, fx), clip_duration
    return assembler._scene_filter(index, duration, fx), None
