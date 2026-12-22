"""Render one scene on its own, as a cached video segment, and preview it with its voice and sounds (#162).

The final video is still made in one FFmpeg pass by :class:`assembler.Assembler`; nothing here changes it. A
**segment** is what that pass draws for one scene (image or clip, camera, punch-in, flash,
blurred background): video only, always encoded the same way so the segments can be joined without re-encoding.

* **Exact length, no drift.** The frames of a scene come from the cumulative bounds of the voice,
  ``round(end * fps) - round(start * fps)``, never from a rounding scene by scene: the segments always add up to
  ``round(total * fps)`` frames and the cut is never more than half a frame from the voice.
* **Cache.** ``segments/index.json`` keeps, by scene, the key of what was drawn. The key hashes the filter chain
  (camera, flash, fit…), the source file and the encoding, so any change that alters a pixel redoes that scene
  and no other. Same key = no FFmpeg call.
* **Captions are not in the segment.** A caption event stays on screen until the next group starts, so the last
  words of a scene stay up in the silence that follows, after the cut (see ``tests/test_scene_render.py``):
  burning them in would cut them at the border. They stay in the final pass.
* **Preview.** The segment, the slice of the voice of the scene and the sounds that fall in it, placed as in the
  final video; no music (a global choice, judged on the whole video).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

from . import ambience, events
from . import run_state as rs
from .assembler import Assembler
from .clips import ClipGenerator, clip_file
from .config import Settings
from .effects import AssemblyOptions, Effects, build_effects
from .motion_writer import write_json_atomic
from .scene2d_choices import CHOICES
from .timeline import Timeline
from .tools import ffmpeg
from .transitions import write_slide
from .utils import probe_duration
from .visuals import scene_image
from .visuals.images import sha256

SEGMENTS_DIR = "segments"
INDEX = "index.json"
#: Intermediate quality: high, as the segments are encoded once more by the final pass; ``veryfast`` keeps the
#: wait short for little gain on an intermediate file.
SEGMENT_CRF = 14
SEGMENT_PRESET = "veryfast"


class SegmentEntry(BaseModel):
    """A segment as it was drawn (``segments/index.json``); ``file`` is relative to the ``segments`` folder."""

    key: str
    frames: int
    fps: int
    file: str
    sha256: str


class SegmentsIndex(BaseModel):
    scenes: dict[str, SegmentEntry] = Field(default_factory=dict)
    #: The joined segments with the captions burnt in (``segments/captioned.mp4``): redone only when a segment, the
    #: captions or the encoding changes, so a new music or sound only mixes the audio again (#163).
    captioned: SegmentEntry | None = None
    #: The slides between two scenes (#306), by arriving scene.
    transitions: dict[str, SegmentEntry] = Field(default_factory=dict)

    @classmethod
    def load(cls, folder: Path) -> SegmentsIndex:
        """Tolerant: a missing or broken file means « nothing rendered yet »."""
        try:
            return cls.model_validate_json((folder / INDEX).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(folder / INDEX, self.model_dump())


@dataclass(frozen=True)
class Segment:
    index: int
    path: Path
    frames: int
    fps: int
    #: True when the cached file was kept (no FFmpeg call).
    reused: bool


def frame_counts(durations: list[float], fps: int) -> list[int]:
    """Frames of each scene from the cumulative bounds: the error never builds up (at most half a frame)."""
    bounds = [0]
    total = 0.0
    for duration in durations:
        total += duration
        bounds.append(round(total * fps))
    return [bounds[i + 1] - bounds[i] for i in range(len(durations))]


@dataclass
class RenderInputs:
    """What the video is made of, read from the run (no API, no network)."""

    timeline: Timeline
    visuals: list[Path | None]
    clips: list[Path | None]
    effects: Effects
    frames: list[int]
    fps: int

    @property
    def count(self) -> int:
        return len(self.timeline.scenes)


def load_inputs(settings: Settings, run_dir: Path) -> RenderInputs:
    """Read the timeline, the images, the clips and the edit choices of a run, as the final assembly does.

    Raises:
        ValueError: with a French message when the run has no voice timeline yet.
    """
    from .pipeline import Pipeline  # lazy: the pipeline imports this module's neighbours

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
        Pipeline._raw_scenes(run_dir),
        options,
    )
    fps = settings.assembler.fps
    return RenderInputs(
        timeline, visuals, clips, effects, frame_counts([s.duration for s in timeline.scenes], fps), fps
    )


def _chain(assembler: Assembler, inputs: RenderInputs, index: int) -> tuple[str, float | None]:
    """The video filter chain of scene ``index`` (the very one of the final pass) and its clip length, if any."""
    duration = inputs.frames[index] / inputs.fps
    fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
    clip = inputs.clips[index]
    if clip is not None:
        clip_duration = probe_duration(clip)
        return assembler._clip_filter(duration, clip_duration, index, fx), clip_duration
    return assembler._scene_filter(index, duration, fx), None


def segment_key(settings: Settings, source: Path, chain: str, frames: int, still: bool) -> str:
    """Hash of everything that changes a pixel of the segment (the filter chain, the source, the encoding)."""
    cfg = settings.assembler
    parts: list[Any] = [
        chain,
        sha256(source),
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
    return hashlib.sha256(json.dumps(parts, default=str).encode("utf-8")).hexdigest()[:16]


def _is_2d(run_dir: Path, index: int) -> bool:
    """Whether scene ``index`` is drawn by the 2D engine (#180): accepted layer drawings, no clip."""
    from .motion2d.render import is_2d  # lazy: NumPy and OpenCV are loaded only for a 2D scene

    return is_2d(run_dir, index, False)


def _render_scene_2d(settings: Settings, run_dir: Path, index: int, inputs: RenderInputs, force: bool) -> Segment:
    """Draw a 2D scene into its segment: same file, same encoding, same frame count, cached by its drawings.

    The flash of the first frames stays; the scene gets no Ken Burns, punch-in nor camera move.
    """
    from .motion2d.render import render_2d, scene_setup, segment_key_2d

    frames, fps = inputs.frames[index], inputs.fps
    fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
    flash = Assembler(settings)._flash(fx)
    setup = scene_setup(settings, run_dir, index, inputs)
    key = segment_key_2d(setup, flash)
    folder = run_dir / SEGMENTS_DIR
    target = folder / f"scene_{index:02d}.mp4"
    cache = SegmentsIndex.load(folder)
    entry = cache.scenes.get(str(index))
    if not force and entry and entry.key == key and target.exists() and sha256(target) == entry.sha256:
        events.scene("segments", index, "reused")
        return Segment(index, target, frames, fps, True)
    events.scene("segments", index, "started", detail="dessin animé 2D")
    folder.mkdir(parents=True, exist_ok=True)
    width, height = settings.assembler.size
    resize = f"scale={width}:{height}:flags=lanczos," if (width, height) != (1080, 1920) else ""
    render_2d(setup, target, index, f"{resize}setsar=1{flash},format=yuv420p")
    cache.scenes[str(index)] = SegmentEntry(key=key, frames=frames, fps=fps, file=target.name, sha256=sha256(target))
    cache.save(folder)
    events.scene("segments", index, "done", detail=f"{frames} images")
    return Segment(index, target, frames, fps, False)


def render_scene(
    settings: Settings, run_dir: Path, index: int, inputs: RenderInputs | None = None, force: bool = False
) -> Segment:
    """Draw scene ``index`` into ``segments/scene_NN.mp4``, or keep the cached file when nothing changed.

    Raises:
        ValueError: for an unknown scene, or a scene without an image.
        RuntimeError: when FFmpeg fails.
    """
    inputs = inputs or load_inputs(settings, run_dir)
    if not 0 <= index < inputs.count:
        raise ValueError(f"Scène inconnue : {index} (la vidéo en a {inputs.count}, à partir de 0).")
    clip, visual = inputs.clips[index], inputs.visuals[index]
    if clip is None and _is_2d(run_dir, index):
        return _render_scene_2d(settings, run_dir, index, inputs, force)
    source = clip if clip is not None else visual
    if source is None:
        raise ValueError(
            f"La scène {index + 1} n'a ni image ni clip : dessinez d'abord son image clé "
            "(bouton « Dessiner l'image clé »)."
        )
    assembler = Assembler(settings)
    chain, _clip_duration = _chain(assembler, inputs, index)
    frames, fps = inputs.frames[index], inputs.fps
    folder = run_dir / SEGMENTS_DIR
    key = segment_key(settings, source, chain, frames, clip is None)
    target = folder / f"scene_{index:02d}.mp4"
    cache = SegmentsIndex.load(folder)
    entry = cache.scenes.get(str(index))
    if not force and entry and entry.key == key and target.exists() and sha256(target) == entry.sha256:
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
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        new.unlink(missing_ok=True)
        logger.error(f"FFmpeg (segment {index}) : {result.stderr[-2000:]}")
        raise RuntimeError(f"Le rendu de la scène {index + 1} a échoué : voir le journal.")
    new.replace(target)
    cache.scenes[str(index)] = SegmentEntry(key=key, frames=frames, fps=fps, file=target.name, sha256=sha256(target))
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
    key = hashlib.sha256(f"{sha256(previous.path)}:{sha256(segment.path)}:{n}".encode()).hexdigest()[:16]
    cache = SegmentsIndex.load(folder)
    kept = cache.transitions.get(str(index))
    if kept and kept.key == key and target.exists() and sha256(target) == kept.sha256:
        return target
    if not write_slide(previous.path, previous.frames, segment.path, target, segment.frames, segment.fps, n):
        logger.warning(f"Scène {index + 1} : la transition n'a pas pu être faite, coupure franche.")
        return segment.path
    cache.transitions[str(index)] = SegmentEntry(
        key=key, frames=segment.frames, fps=segment.fps, file=target.name, sha256=sha256(target)
    )
    cache.save(folder)
    return target


def assemble_from_segments(
    settings: Settings,
    run_dir: Path,
    output: Path,
    music_path: Path | None = None,
    music_start: float = 0.0,
    music_gain_db: float = 0.0,
) -> Path:
    """The final video from the scene segments (#163): the same montage as the one-pass assembly.

    1. every scene has an up-to-date segment (only the stale ones are drawn, nothing is paid);
    2. the segments are joined and the captions burnt in, in one video encoding at the final quality (cached in
       ``segments/captioned.mp4``: redone only when a segment or the captions change);
    3. the whole audio is mixed in one pass (voice, music with ducking, sounds, the logic of the one-pass
       assembly) under that video, which is copied.

    Raises:
        RuntimeError: when FFmpeg fails.
        ValueError: when a scene has neither image nor clip, or the run has no voice yet.
    """
    inputs = load_inputs(settings, run_dir)
    segments = [render_scene(settings, run_dir, index, inputs) for index in range(inputs.count)]
    names = [transitioned(settings, run_dir, segment, inputs).name for segment in segments]
    folder = run_dir / SEGMENTS_DIR
    cache = SegmentsIndex.load(folder)
    (folder / "concat.txt").write_text("".join(f"file '{name}'\n" for name in names), encoding="utf-8")
    captions = run_dir / rs.CAPTIONS
    if not captions.exists():
        raise ValueError("captions.ass absent : faites d'abord les sous-titres.")
    cfg = settings.assembler
    key = hashlib.sha256(
        json.dumps(
            [
                # A slide is a different file: its own key, so that videos without one keep theirs.
                [
                    cache.transitions[str(i)].key if names[i].startswith("trans_") else cache.scenes[str(i)].key
                    for i in range(inputs.count)
                ],
                sha256(captions),
                cfg.fps,
                cfg.size,
            ],
            default=str,
        ).encode("utf-8")
    ).hexdigest()[:16]
    assembler = Assembler(settings)
    captioned = folder / "captioned.mp4"
    kept = cache.captioned
    if not (kept and kept.key == key and captioned.exists() and sha256(captioned) == kept.sha256):
        new = captioned.with_name("captioned.new.mp4")
        result = subprocess.run(
            assembler.build_captioned_command(folder / "concat.txt", captions, new), capture_output=True, text=True
        )
        if result.returncode != 0:
            new.unlink(missing_ok=True)
            logger.error(f"FFmpeg (sous-titres) : {result.stderr[-3000:]}")
            raise RuntimeError("FFmpeg assembly failed")
        new.replace(captioned)
        cache.captioned = SegmentEntry(
            key=key, frames=sum(inputs.frames), fps=cfg.fps, file=captioned.name, sha256=sha256(captioned)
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
    result = subprocess.run(cmd, capture_output=True, text=True)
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
    from .scene2d_choices import choice_of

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
        f"La scène {index + 1} est en mode « Moteur 2D », mais ses calques ne sont pas encore dessinés (ou un dessin "
        "a été refusé) : l'aperçu montrerait l'image fixe. Cliquez « Dessiner les calques » dans le bloc Moteur 2D, "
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
        f"scène{'s' if plural else ''} {numbers} : mode Moteur 2D sans calques dessinés, la vidéo "
        f"{'les' if plural else 'la'} montrera en image fixe. Dessinez les calques dans le bloc Moteur 2D, "
        "ou choisissez « Image fixe »."
    )


def preview_stale(run_dir: Path, index: int) -> bool:
    """Whether the preview of a scene is older than something it shows or plays (#288). By file dates only.

    No preview, nothing stale. ``segments/index.json`` is not looked at: the render writes it.
    """
    # Imported here: the layers need NumPy and OpenCV, which a command without the 2D engine never loads.
    from .layers.generator import INDEX as LAYERS_INDEX
    from .layers.generator import LAYERS_DIR, LayerGenerator

    preview = run_dir / SEGMENTS_DIR / f"preview_{index:02d}.mp4"
    if not preview.is_file():
        return False
    visuals = run_dir / rs.VISUALS_DIR
    sources = [
        scene_image(visuals, index),
        clip_file(run_dir / rs.CLIPS_DIR, index),
        run_dir / rs.VOICE,
        run_dir / rs.TIMELINE,
        run_dir / rs.ASSEMBLY,
        run_dir / rs.AMBIENCE,
        visuals / LAYERS_DIR / CHOICES,
    ]
    layers = LayerGenerator.load_index(visuals)
    mine = layers.scenes.get(str(index))
    if mine is not None:
        sources.append(visuals / LAYERS_DIR / LAYERS_INDEX)
        sources += [visuals / LAYERS_DIR / layers.layers[i].file for i in mine.layers if i in layers.layers]
    if index and index in (AssemblyOptions.load(run_dir).transition_scenes or []):
        # The slide shows the end of the scene before.
        sources += [scene_image(visuals, index - 1), clip_file(run_dir / rs.CLIPS_DIR, index - 1)]
    made = preview.stat().st_mtime_ns
    return any(path is not None and path.is_file() and path.stat().st_mtime_ns > made for path in sources)


def render_preview(settings: Settings, run_dir: Path, index: int) -> Path:
    """The segment of scene ``index`` with its slice of the voice: ``segments/preview_NN.mp4``.

    Free (no API call). Never reused by the final assembly. No music. A scene meant for the 2D engine whose drawings
    are not made is refused with a French message rather than previewed as a still image, which looked like a
    render that ignored the engine.
    """
    inputs = load_inputs(settings, run_dir)
    why = undrawn_2d(run_dir, index, inputs.clips[index] is not None) if index < len(inputs.clips) else None
    if why:
        raise ValueError(why)
    segment = render_scene(settings, run_dir, index, inputs)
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
        str(transitioned(settings, run_dir, segment, inputs)),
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
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        new.unlink(missing_ok=True)
        logger.error(f"FFmpeg (aperçu {index}) : {result.stderr[-2000:]}")
        raise RuntimeError(f"L'aperçu de la scène {index + 1} a échoué : voir le journal.")
    new.replace(target)
    events.scene("preview", index, "done", detail=f"{length:.1f} s")
    return target
