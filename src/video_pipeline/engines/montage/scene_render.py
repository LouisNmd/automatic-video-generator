"""Render one scene on its own as a cached video segment, join the scenes of the montage, and preview one of them.

The final video is one diagram filmed by a camera (``diagram_segments``, #513). The scenes that move inside their
frame, a clip or 2D drawings, are first rendered here, **without any camera**: the diagram takes its pictures from
these segments.

* **Exact length, no drift.** The frames of a scene come from the cumulative bounds of the voice,
  ``round(end * fps) - round(start * fps)``, never from a rounding scene by scene.
* **Cache.** ``index.json``, beside the segments, keeps by scene the key of what was drawn: the filter chain or the
  drawings, the source file and the encoding. Same key = no FFmpeg call.
* **Captions are not in a segment.** A caption stays on screen until the next group starts: they are burnt into the
  joined video.
* **Preview.** The segment of the montage, the slice of the voice of the scene and the sounds that fall in it, placed
  as in the final video; no music (a global choice, judged on the whole video).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from ...connectors import ffmpeg as ffmpeg_runner
from ...core import events
from ...core import run_state as rs
from ...core.config import Settings
from ...core.hashing import sha256_file, sha256_json
from ...core.segments import (
    SEGMENT_CRF,
    SEGMENT_PRESET,
    SEGMENTS_DIR,
    RenderInputs,
    Segment,
    SegmentEntry,
    SegmentsIndex,
)
from ...core.tools import ffmpeg
from ..sound import ambience
from .assembler import Assembler
from .inputs import clip_chain, load_inputs
from .preview_state import PreviewState


def segment_key(settings: Settings, source: Path, chain: str, frames: int) -> str:
    """Hash of everything that changes a pixel of the segment (the filter chain, the source, the encoding)."""
    cfg = settings.assembler
    parts: list[Any] = [
        chain,
        sha256_file(source),
        frames,
        cfg.fps,
        cfg.size,
        SEGMENT_CRF,
        SEGMENT_PRESET,
        settings.clips.min_speed,
    ]
    return sha256_json(parts, ensure_ascii=True, sort_keys=False, default=str)[:16]


def _is_2d(run_dir: Path, index: int) -> bool:
    """Whether scene ``index`` is drawn by the 2D engine (#180): accepted layer drawings, no clip."""
    # Late: it loads NumPy and OpenCV, for a 2D scene only.
    from ..motion2d.render import is_2d

    return is_2d(run_dir, index, False)


def _render_scene_2d(
    settings: Settings, run_dir: Path, index: int, inputs: RenderInputs, force: bool, folder: Path
) -> Segment:
    """Draw a 2D scene into its segment: same file, same encoding, same frame count, cached by its drawings."""
    # Late: it loads NumPy and OpenCV, for a 2D scene only.
    from ..motion2d.render import render_2d, scene_setup, segment_key_2d

    frames, fps = inputs.frames[index], inputs.fps
    setup = scene_setup(settings, run_dir, index, inputs)
    key = segment_key_2d(setup)
    target = folder / f"scene_{index:02d}.mp4"
    cache = SegmentsIndex.load(folder)
    entry = cache.scenes.get(str(index))
    if not force and entry and entry.key == key and target.exists() and sha256_file(target) == entry.sha256:
        if entry.notes:  # still true of the scene as it is now
            entry.seen = _scene_state(settings, run_dir, index)
            cache.save(folder)
        events.scene("segments", index, "reused")
        return Segment(index, target, frames, fps, True)
    events.scene("segments", index, "started", detail="dessin animé 2D")
    folder.mkdir(parents=True, exist_ok=True)
    width, height = settings.assembler.size
    resize = f"scale={width}:{height}:flags=lanczos," if (width, height) != (1080, 1920) else ""
    render_2d(setup, target, index, f"{resize}setsar=1,format=yuv420p")
    notes = list(setup.inputs.notes)
    if setup.degraded:
        key = f"{key}-flat"  # not the segment that was asked for: made again at the next render
    seen = _scene_state(settings, run_dir, index) if notes else None
    cache.scenes[str(index)] = SegmentEntry(
        key=key, frames=frames, fps=fps, file=target.name, sha256=sha256_file(target), notes=notes, seen=seen
    )
    cache.save(folder)
    events.scene("segments", index, "done", detail=f"{frames} images")
    return Segment(index, target, frames, fps, False)


def _scene_state(settings: Settings, run_dir: Path, index: int) -> str | None:

    return PreviewState(settings, run_dir).fingerprint(index)


def render_scene(
    settings: Settings,
    run_dir: Path,
    index: int,
    inputs: RenderInputs | None = None,
    force: bool = False,
    folder: Path | None = None,
) -> Segment:
    """Draw scene ``index`` (its clip or its 2D drawings) into ``segments/scene_NN.mp4``, or keep the cached file.

    ``folder`` draws it elsewhere, with its own index (the pictures of the montage, in ``segments/sources``).

    Raises:
        ValueError: for an unknown scene, or a scene that has nothing that moves.
        RuntimeError: when FFmpeg fails.
    """
    inputs = inputs or load_inputs(settings, run_dir)
    if not 0 <= index < inputs.count:
        raise ValueError(f"Scène inconnue : {index} (la vidéo en a {inputs.count}, à partir de 0).")
    clip = inputs.clips[index]
    if clip is None and _is_2d(run_dir, index):
        return _render_scene_2d(settings, run_dir, index, inputs, force, folder or run_dir / SEGMENTS_DIR)
    if clip is None:
        raise ValueError(f"La scène {index + 1} n'a ni clip ni dessin animé : rien à rendre à part.")
    chain, _clip_duration = clip_chain(Assembler(settings), inputs, index)
    frames, fps = inputs.frames[index], inputs.fps
    folder = folder or run_dir / SEGMENTS_DIR
    key = segment_key(settings, clip, chain, frames)
    target = folder / f"scene_{index:02d}.mp4"
    cache = SegmentsIndex.load(folder)
    entry = cache.scenes.get(str(index))
    if not force and entry and entry.key == key and target.exists() and sha256_file(target) == entry.sha256:
        events.scene("segments", index, "reused")
        return Segment(index, target, frames, fps, True)

    events.scene("segments", index, "started")
    folder.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg(), "-v", "error", "-y", "-i", str(clip)]
    new = target.with_name(target.stem + ".new.mp4")
    cmd += [
        "-vf",
        chain,
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        SEGMENT_PRESET,
        "-crf",
        str(SEGMENT_CRF),
        "-r",
        str(fps),
        "-pix_fmt",
        "yuv420p",
        "-frames:v",
        str(frames),
        str(new),
    ]
    result = ffmpeg_runner.run(cmd)
    if result.returncode != 0:
        new.unlink(missing_ok=True)
        logger.error(f"FFmpeg (segment {index}) : {result.stderr[-2000:]}")
        raise RuntimeError(f"Le rendu de la scène {index + 1} a échoué : voir le journal.")
    new.replace(target)
    cache.scenes[str(index)] = SegmentEntry(
        key=key, frames=frames, fps=fps, file=target.name, sha256=sha256_file(target)
    )
    cache.save(folder)
    events.scene("segments", index, "done", detail=f"{frames} images")
    return Segment(index, target, frames, fps, False)


def _diagram_segments(settings: Settings, run_dir: Path, inputs: RenderInputs) -> list[tuple[str, str]]:
    """The file and the key of each scene of the montage, drawn when stale."""
    # Late: it loads NumPy and OpenCV.
    from .diagram_segments import DiagramInputs, render_diagram

    diagram = DiagramInputs(settings, run_dir, inputs, render_scene)
    segments = [render_diagram(run_dir, index, diagram) for index in range(inputs.count)]
    cache = SegmentsIndex.load(run_dir / SEGMENTS_DIR)
    return [(s.path.name, cache.diagram[str(s.index)].key) for s in segments]


def assemble_from_segments(
    settings: Settings,
    run_dir: Path,
    output: Path,
    music_path: Path | None = None,
    music_start: float = 0.0,
    music_gain_db: float = 0.0,
) -> Path:
    """The final video from the scene segments (#163): its only assembly since #452.

    1. every scene of the montage has an up-to-date segment (only the stale ones are drawn, nothing is paid);
    2. the segments are joined and the captions burnt in, in one video encoding at the final quality (cached in
       ``segments/captioned.mp4``: redone only when a segment or the captions change);
    3. the whole audio is mixed in one pass (voice, music with ducking, sounds) under that video, which is copied.

    Raises:
        RuntimeError: when FFmpeg fails.
        ValueError: when a scene has neither image nor clip, or the run has no voice yet.
    """
    inputs = load_inputs(settings, run_dir)
    drawn = _diagram_segments(settings, run_dir, inputs)
    folder = run_dir / SEGMENTS_DIR
    cache = SegmentsIndex.load(folder)
    (folder / "concat.txt").write_text("".join(f"file '{name}'\n" for name, _ in drawn), encoding="utf-8")
    captions = run_dir / rs.CAPTIONS
    if not captions.exists():
        raise ValueError("captions.ass absent : faites d'abord les sous-titres.")
    cfg = settings.assembler
    parts: list[object] = [
        [key for _, key in drawn],
        sha256_file(captions),
        cfg.fps,
        cfg.size,
    ]
    key = sha256_json(parts, ensure_ascii=True, sort_keys=False, default=str)[:16]
    assembler = Assembler(settings)
    captioned = folder / "captioned.mp4"
    kept = cache.captioned
    if not (kept and kept.key == key and captioned.exists() and sha256_file(captioned) == kept.sha256):
        new = captioned.with_name("captioned.new.mp4")
        result = ffmpeg_runner.run(assembler.build_captioned_command(folder / "concat.txt", captions, new))
        if result.returncode != 0:
            new.unlink(missing_ok=True)
            logger.error(f"FFmpeg (sous-titres) : {result.stderr[-3000:]}")
            raise RuntimeError("FFmpeg assembly failed")
        new.replace(captioned)
        cache.captioned = SegmentEntry(
            key=key, frames=sum(inputs.frames), fps=cfg.fps, file=captioned.name, sha256=sha256_file(captioned)
        )
        cache.save(folder)
    total = sum(scene.duration for scene in inputs.timeline.scenes)
    temp = output.with_name(output.stem + ".new.mp4")
    cmd = assembler.build_mux_command(
        captioned,
        run_dir / rs.VOICE,
        temp,
        total,
        music_path,
        music_start,
        music_gain_db,
        ambience.backgrounds(run_dir, inputs.timeline),
    )
    logger.info("Assemblage à partir des scènes rendues")
    result = ffmpeg_runner.run(cmd)
    if result.returncode != 0:
        temp.unlink(missing_ok=True)
        logger.error(f"FFmpeg (audio) : {result.stderr[-3000:]}")
        raise RuntimeError("FFmpeg assembly failed")
    temp.replace(output)
    logger.info(f"Final video saved to {output}")
    return output


def render_preview(settings: Settings, run_dir: Path, index: int) -> Path:
    """The segment of scene ``index`` with its slice of the voice: ``segments/preview_NN.mp4``.

    Free (no API call). Never reused by the final assembly. No music.
    """
    # Late: it loads NumPy and OpenCV.
    from .diagram_segments import DiagramInputs, render_diagram

    inputs = load_inputs(settings, run_dir)
    segment = render_diagram(run_dir, index, DiagramInputs(settings, run_dir, inputs, render_scene))
    voice = run_dir / rs.VOICE
    if not voice.exists():
        raise ValueError("voice.mp3 absent : faites d'abord la voix.")
    cfg = settings.assembler
    start = sum(inputs.frames[:index]) / inputs.fps
    length = segment.frames / inputs.fps
    cmd = [
        ffmpeg(),
        "-v",
        "error",
        "-y",
        "-i",
        str(segment.path),
        "-ss",
        f"{start:.6f}",
        "-t",
        f"{length:.6f}",
    ]
    cmd += ["-i", str(voice)]
    filters = [f"[1:a]volume={cfg.voice_volume}[aout]"]
    background = ambience.background_of(run_dir, inputs.timeline, index)
    if background is not None:  # the background sound of the scene (#276), mixed as in the final video
        cmd += ["-i", str(background.path)]
        filters = Assembler(settings)._audio_filters(
            length, False, 0.0, voice_input=1, music_input=2, backgrounds=[background], ambience_input=2
        )
    target = run_dir / SEGMENTS_DIR / f"preview_{index:02d}.mp4"
    new = target.with_name(target.stem + ".new.mp4")
    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{length:.6f}",
        "-movflags",
        "+faststart",
        str(new),
    ]
    result = ffmpeg_runner.run(cmd)
    if result.returncode != 0:
        new.unlink(missing_ok=True)
        logger.error(f"FFmpeg (aperçu {index}) : {result.stderr[-2000:]}")
        raise RuntimeError(f"L'aperçu de la scène {index + 1} a échoué : voir le journal.")
    new.replace(target)

    PreviewState(settings, run_dir).record(index)
    events.scene("preview", index, "done", detail=f"{length:.1f} s")
    return target
