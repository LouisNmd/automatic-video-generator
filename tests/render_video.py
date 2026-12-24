"""The final video as the app makes it, from loose files: a small run is laid out, then assembled from its segments."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline
from video_pipeline.engines.montage.scene_render import assemble_from_segments


def render_video(
    settings: Settings,
    images: list[Path | None],
    durations: list[float],
    voice: Path,
    captions: Path,
    output: Path,
    *,
    music: Path | None = None,
    music_start: float = 0.0,
    clips: list[Path | None] | None = None,
    options: AssemblyOptions | None = None,
    scenes: list[dict[str, Any]] | None = None,
) -> Path:
    """Lay out ``output``'s run next to it (one scene per duration) and assemble it.

    ``images`` may hold ``None`` for a scene shown by its clip; ``scenes`` are the script's scenes, when their beats
    or key words matter.
    """
    run = output.parent / f"run_{output.stem}"
    (run / rs.VISUALS_DIR).mkdir(parents=True)
    for index, image in enumerate(images):
        if image is not None:
            shutil.copyfile(image, run / rs.VISUALS_DIR / f"scene_{index:02d}{image.suffix}")
    settings = settings.model_copy(deep=True)
    settings.clips.enabled = bool(clips and any(clips))
    if settings.clips.enabled:
        (run / rs.CLIPS_DIR).mkdir()
        for index, clip in enumerate(clips or []):
            if clip is not None:
                shutil.copyfile(clip, run / rs.CLIPS_DIR / f"scene_{index:02d}{clip.suffix}")
    timeline, start = [], 0.0
    for index, duration in enumerate(durations):
        timeline.append(SceneTiming(index=index, text="", audio_path="", start=start, duration=duration, words=[]))
        start += duration
    Timeline(voice_engine="edge-tts", scenes=timeline).save(run / rs.TIMELINE)
    script = {"title": "t", "scenes": scenes or [{"text": "", "beat": "context"} for _ in durations]}
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    shutil.copyfile(voice, run / rs.VOICE)
    shutil.copyfile(captions, run / rs.CAPTIONS)
    (options or AssemblyOptions()).save(run)
    return assemble_from_segments(settings, run, output, music, music_start)
