"""Render one scene on its own, as a cached video segment, and preview it with its voice and sounds (#162).

The final video is made from **segments** (#163), with the filters of :class:`assembler.Assembler`. A segment
is the picture of one scene (image or clip, camera, punch-in, flash,
blurred background): video only, always encoded the same way so the segments can be joined without re-encoding.

* **Exact length, no drift.** The frames of a scene come from the cumulative bounds of the voice,
  ``round(end * fps) - round(start * fps)``, never from a rounding scene by scene: the segments always add up to
  ``round(total * fps)`` frames and the cut is never more than half a frame from the voice.
* **Cache.** ``segments/index.json`` keeps, by scene, the key of what was drawn. The key hashes the filter chain
  (camera, flash, fit…), the source file and the encoding, so any change that alters a pixel redoes that scene
  and no other. Same key = no FFmpeg call.
* **Captions are not in the segment.** A caption event stays on screen until the next group starts, so the last
  words of a scene stay up in the silence that follows, after the cut (see ``tests/test_scene_render.py``):
  burning them in would cut them at the border. They are burnt into the joined video.
* **Preview.** The segment, the slice of the voice of the scene and the sounds that fall in it, placed as in the
  final video; no music (a global choice, judged on the whole video).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

from ...connectors import ffmpeg as ffmpeg_runner
from ...core import events
from ...core import run_state as rs
from ...core.config import Settings
from ...core.hashing import sha256_file, sha256_json, sha256_text
from ...core.scene2d_choices import choice_of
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
from .inputs import load_inputs, video_chain
from .preview_state import PreviewState
from .transitions import write_slide


def segment_key(settings: Settings, source: Path, chain: str, frames: int, still: bool) -> str:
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
    if still:
        # How the still is prepared (blurred background for a landscape image) is outside the chain.
        parts += [settings.visuals.fit, settings.visuals.blur_above_ratio, cfg.ken_burns]
    return sha256_json(parts, ensure_ascii=True, sort_keys=False, default=str)[:16]


def _is_2d(run_dir: Path, index: int) -> bool:
    """Whether scene ``index`` is drawn by the 2D engine (#180): accepted layer drawings, no clip."""
    # Late: it loads NumPy and OpenCV, for a 2D scene only.
    from ..motion2d.render import is_2d

    return is_2d(run_dir, index, False)


def _render_scene_2d(
    settings: Settings, run_dir: Path, index: int, inputs: RenderInputs, force: bool, folder: Path
) -> Segment:
    """Draw a 2D scene into its segment: same file, same encoding, same frame count, cached by its drawings.

    The flash of the first frames stays; the scene has its own camera (#409) and no punch-in.
    """
    # Late: it loads NumPy and OpenCV, for a 2D scene only.
    from ..motion2d.render import render_2d, scene_setup, segment_key_2d

    frames, fps = inputs.frames[index], inputs.fps
    fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
    flash = Assembler(settings)._flash(fx)
    setup = scene_setup(settings, run_dir, index, inputs)
    key = segment_key_2d(setup, flash)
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
    render_2d(setup, target, index, f"{resize}setsar=1{flash},format=yuv420p")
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
    """Draw scene ``index`` into ``segments/scene_NN.mp4``, or keep the cached file when nothing changed.

    ``folder`` draws it elsewhere, with its own index: the still segments of the diagram (#514) must not take the
    place of those of the classic montage.

    Raises:
        ValueError: for an unknown scene, or a scene without an image.
        RuntimeError: when FFmpeg fails.
    """
    inputs = inputs or load_inputs(settings, run_dir)
    if not 0 <= index < inputs.count:
        raise ValueError(f"Scène inconnue : {index} (la vidéo en a {inputs.count}, à partir de 0).")
    clip, visual = inputs.clips[index], inputs.visuals[index]
    if clip is None and _is_2d(run_dir, index):
        return _render_scene_2d(settings, run_dir, index, inputs, force, folder or run_dir / SEGMENTS_DIR)
    source = clip if clip is not None else visual
    if source is None:
        raise ValueError(
            f"La scène {index + 1} n'a ni image ni clip : dessinez d'abord son image clé "
            "(bouton « Dessiner l'image clé »)."
        )
    assembler = Assembler(settings)
    chain, _clip_duration = video_chain(assembler, inputs, index)
    frames, fps = inputs.frames[index], inputs.fps
    folder = folder or run_dir / SEGMENTS_DIR
    key = segment_key(settings, source, chain, frames, clip is None)
    target = folder / f"scene_{index:02d}.mp4"
    cache = SegmentsIndex.load(folder)
    entry = cache.scenes.get(str(index))
    if not force and entry and entry.key == key and target.exists() and sha256_file(target) == entry.sha256:
        events.scene("segments", index, "reused")
        return Segment(index, target, frames, fps, True)

    events.scene("segments", index, "started")
    folder.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg(), "-v", "error", "-y"]
    if clip is not None:
        cmd += ["-i", str(clip)]
    else:
        assert visual is not None
        (folder / ".render").mkdir(exist_ok=True)
        still = assembler.prepare_still(visual, folder / ".render" / f"still_{index:02d}.jpg")
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{frames / fps:.6f}", "-i", str(still)]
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


def transitioned(settings: Settings, run_dir: Path, segment: Segment, inputs: RenderInputs) -> Path:
    """The file the video plays for ``segment``: itself, or the segment sliding in over the scene before (#306).

    Cached beside the segments (``trans_NN.mp4``), keyed on both of them: changing a scene redoes only the slide
    that shows it. The segments themselves are untouched. A slide that cannot be made is said, never blocking.
    """
    index = segment.index
    effects = inputs.effects.scenes
    if index == 0 or index >= len(effects) or not effects[index].transition:
        return segment.path
    previous = render_scene(settings, run_dir, index - 1, inputs)
    folder = run_dir / SEGMENTS_DIR
    target = folder / f"trans_{index:02d}.mp4"
    n = settings.assembler.transition_frames
    key = sha256_text(f"{sha256_file(previous.path)}:{sha256_file(segment.path)}:{n}")[:16]
    cache = SegmentsIndex.load(folder)
    kept = cache.transitions.get(str(index))
    if kept and kept.key == key and target.exists() and sha256_file(target) == kept.sha256:
        return target
    if not write_slide(previous.path, previous.frames, segment.path, target, segment.frames, segment.fps, n):
        logger.warning(f"Scène {index + 1} : la transition n'a pas pu être faite, coupure franche.")
        return segment.path
    cache.transitions[str(index)] = SegmentEntry(
        key=key, frames=segment.frames, fps=segment.fps, file=target.name, sha256=sha256_file(target)
    )
    cache.save(folder)
    return target


def _diagram_segments(settings: Settings, run_dir: Path, inputs: RenderInputs) -> list[tuple[str, str]]:
    """The file and the key of each scene of the « schéma animé » montage, drawn when stale."""
    # Late: it loads NumPy and OpenCV.
    from .diagram_segments import DiagramInputs, render_diagram

    diagram = DiagramInputs(settings, run_dir, inputs, render_scene)
    segments = [render_diagram(run_dir, index, diagram) for index in range(inputs.count)]
    cache = SegmentsIndex.load(run_dir / SEGMENTS_DIR)
    return [(s.path.name, cache.diagram[str(s.index)].key) for s in segments]


def _classic_segments(settings: Settings, run_dir: Path, inputs: RenderInputs) -> list[tuple[str, str]]:
    """The same for the classic montage, slides included."""
    segments = [render_scene(settings, run_dir, index, inputs) for index in range(inputs.count)]
    names = [transitioned(settings, run_dir, segment, inputs).name for segment in segments]
    cache = SegmentsIndex.load(run_dir / SEGMENTS_DIR)
    # A slide is a different file: its own key, so that videos without one keep theirs.
    return [
        (name, cache.transitions[str(i)].key if name.startswith("trans_") else cache.scenes[str(i)].key)
        for i, name in enumerate(names)
    ]


def assemble_from_segments(
    settings: Settings,
    run_dir: Path,
    output: Path,
    music_path: Path | None = None,
    music_start: float = 0.0,
    music_gain_db: float = 0.0,
) -> Path:
    """The final video from the scene segments (#163): its only assembly since #452.

    1. every scene has an up-to-date segment (only the stale ones are drawn, nothing is paid);
    2. the segments are joined and the captions burnt in, in one video encoding at the final quality (cached in
       ``segments/captioned.mp4``: redone only when a segment or the captions change);
    3. the whole audio is mixed in one pass (voice, music with ducking, sounds) under that video, which is copied.

    Raises:
        RuntimeError: when FFmpeg fails.
        ValueError: when a scene has neither image nor clip, or the run has no voice yet.
    """
    inputs = load_inputs(settings, run_dir)
    build = _diagram_segments if settings.assembler.montage == "diagram" else _classic_segments
    drawn = build(settings, run_dir, inputs)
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


def undrawn_2d(run_dir: Path, index: int, has_clip: bool) -> str | None:
    """Why a scene meant for the 2D engine cannot be drawn by it yet, or None.

    A scene with a staging is in the 2D mode unless the user chose another one; until its layer drawings are made
    and accepted, the classic path would silently show the still image instead.
    """

    if has_clip:
        return None
    try:
        raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        staging = raw["scenes"][index].get("staging")
    except (OSError, ValueError, KeyError, IndexError, AttributeError):
        return None
    if not staging or choice_of(run_dir / rs.VISUALS_DIR, index).mode not in (None, "2d"):
        return None
    if _is_2d(run_dir, index):
        return None
    return (
        f"La scène {index + 1} est en mode « Moteur 2D », mais son image n'est pas encore prête (pas dessinée, ou "
        "a été refusé) : l'aperçu montrerait l'image fixe. Cliquez « Lancer l'animation 2D » dans le bloc Moteur 2D, "
        "ou choisissez le mode « Image fixe »."
    )


def undrawn_2d_warning(run_dir: Path, count: int, clip_scenes: set[int]) -> str | None:
    """One French warning for the Montage: the 2D scenes the video will show as a still, since their layer drawings
    are not made. Never blocking (Louis, 16 December 2026: a warning, not a block)."""
    missing = [i for i in range(count) if undrawn_2d(run_dir, i, i in clip_scenes)]
    if not missing:
        return None
    numbers = ", ".join(str(i + 1) for i in missing)
    plural = len(missing) > 1
    return (
        f"scène{'s' if plural else ''} {numbers} : mode Moteur 2D sans image prête, la vidéo "
        f"{'les' if plural else 'la'} montrera en image fixe. Lancez l'animation 2D dans le bloc Moteur 2D, "
        "ou choisissez « Image fixe »."
    )


def _preview_picture(settings: Settings, run_dir: Path, index: int, inputs: RenderInputs) -> tuple[Segment, Path]:
    """The segment of a preview and the file it shows."""
    if settings.assembler.montage == "diagram":
        # Late: it loads NumPy and OpenCV.
        from .diagram_segments import DiagramInputs, render_diagram

        segment = render_diagram(run_dir, index, DiagramInputs(settings, run_dir, inputs, render_scene))
        return segment, segment.path
    why = undrawn_2d(run_dir, index, inputs.clips[index] is not None) if index < len(inputs.clips) else None
    if why:
        raise ValueError(why)
    segment = render_scene(settings, run_dir, index, inputs)
    return segment, transitioned(settings, run_dir, segment, inputs)


def render_preview(settings: Settings, run_dir: Path, index: int) -> Path:
    """The segment of scene ``index`` with its slice of the voice: ``segments/preview_NN.mp4``.

    Free (no API call). Never reused by the final assembly. No music. A scene meant for the 2D engine whose drawings
    are not made is refused with a French message rather than previewed as a still image, which looked like a
    render that ignored the engine.
    """
    inputs = load_inputs(settings, run_dir)
    segment, picture = _preview_picture(settings, run_dir, index, inputs)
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
        str(picture),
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
