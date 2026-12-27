"""One scene of the « schéma animé » montage, rendered and kept (#513).

The diagram is one world filmed by a camera: a scene shows pieces of its neighbours, and the last one shows them all.
So the key of a segment holds, besides the pose of the camera at each of its frames, the facts of **every scene that
appears in it**, found by geometry (``World.shown_during``): changing anything else does not change a pixel.

This module loads NumPy and OpenCV: import it late.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property, partial
from pathlib import Path
from typing import Any

from ...core import events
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
from ..diagram import ENGINE_VERSION
from ..diagram.camera import HEIGHT, WIDTH, single_thread
from ..diagram.film import Film, load_film
from ..diagram.living import Living
from ..motion2d.layer import Canvas
from ..motion2d.writer import FrameWriter
from .diagram_sources import Draw, Sources
from .progress import OnFrames

#: Frames between two progress messages.
_PROGRESS_EVERY = 15


@dataclass
class DiagramInputs:
    """What the segments of one video are made of: the world is built once, at the first need."""

    settings: Settings
    run_dir: Path
    render: RenderInputs
    #: ``scene_render.render_scene``, which calls this module and so is not imported from it.
    draw: Draw
    #: The keys already computed: the list of what is to draw asks for them before the drawing does.
    _keys: dict[int, str] = field(default_factory=dict)

    @cached_property
    def sources(self) -> Sources:
        return Sources(self.settings, self.run_dir, self.render, self.draw)

    @cached_property
    def film(self) -> Film:
        film = load_film(self.run_dir, self.sources.clips)
        for i in self.sources.animated:
            frames = self.frame_range(i)
            film.world.blocks[i].picture.living = Living(
                frames.start, len(frames), self.render.fps, partial(self.sources.read, i)
            )
        return film

    def animation(self, shown: int, during: int) -> str | None:
        """What of the animation of scene ``shown`` is seen while scene ``during`` plays: its hash."""
        if shown not in self.sources.animated:
            return None
        if shown == during:
            made = self.sources.segment(shown)
            return None if made is None else made[1]
        # A neighbour only shows one of its ends: the last once past, the first before it starts.
        image = self.sources.end_image(shown, last=shown < during)
        return None if image is None else sha256_file(image)

    def frame_range(self, index: int) -> range:
        start = sum(self.render.frames[:index])
        return range(start, start + self.render.frames[index])

    @cached_property
    def facts(self) -> list[list[Any]]:
        """By scene, everything its block and its drawing are made of."""
        world, film = self.film.world, self.film
        found = []
        for i, path in enumerate(film.drawings):
            sheet = world.inputs.plan.sheet(i)
            belief = world.belief_of(sheet)
            members = [n.name for n in (sheet.left, sheet.right) if n.kind == "character" and n.name in film.cast_files]
            cast = [
                [k, sha256_file(film.cast_files[k]), world.inputs.cast[k].head, world.inputs.cast[k].name]
                for k in members
            ]
            timing = world.inputs.timings[i]
            found.append(
                [
                    sheet.model_dump(mode="json"),
                    None if belief is None else belief.model_dump(mode="json"),
                    world.inputs.sightings.scene(i).model_dump(mode="json"),
                    sha256_file(path),
                    [world.cuts[i], world.cuts[i + 1]],
                    [[w.text, w.start, w.end] for w in timing.words],
                    world.inputs.captions_top[i],
                    [round(float(v), 4) for v in (*world.positions[i], world.tilts[i])],
                    i in world.dives,
                    cast,
                ]
            )
        return found

    def key(self, index: int) -> str:
        if index not in self._keys:
            self._keys[index] = self._key(index)
        return self._keys[index]

    def _key(self, index: int) -> str:
        world, frames, cfg = self.film.world, self.frame_range(index), self.settings.assembler
        shown = world.shown_during(frames, self.render.fps)
        parts: list[Any] = [
            ENGINE_VERSION,
            self.render.fps,
            cfg.size,
            SEGMENT_CRF,
            SEGMENT_PRESET,
            world.theme,
            len(frames),
            frames.start,
            # The pose at each frame sums up the neighbours and the layout of the world.
            [[round(float(v), 4) for v in world.camera.pose(n / self.render.fps)] for n in frames],
            [[j, self.facts[j], self.animation(j, index)] for j in shown],
            [
                [j, [round(float(v), 1) for v in (*link.points[0], *link.points[-1])], link.word, link.cut]
                for j, link in enumerate(world.links)
                if j in shown or j + 1 in shown
            ],
        ]
        return sha256_json(parts, ensure_ascii=True, sort_keys=True, default=str)[:16]


def _write(inputs: DiagramInputs, index: int, target: Path, on_frame: OnFrames | None = None) -> None:
    world, frames, fps = inputs.film.world, inputs.frame_range(index), inputs.render.fps
    width, height = inputs.settings.assembler.size
    resize = f"scale={width}:{height}:flags=lanczos," if (width, height) != (WIDTH, HEIGHT) else ""
    writer = FrameWriter(target, Canvas(WIDTH, HEIGHT), fps, len(frames), vf=f"{resize}setsar=1,format=yuv420p")
    try:
        with single_thread(), writer:
            for done, number in enumerate(frames):
                if on_frame is None and done % _PROGRESS_EVERY == 0:
                    events.progress("segments", f"Scène {index + 1} : image {done} sur {len(frames)}")
                writer.write(world.frame(number, fps))
                if on_frame is not None:
                    on_frame(1)
    finally:
        inputs.sources.close()


def is_drawn(run_dir: Path, index: int, key: str) -> bool:
    """Whether the segment of scene ``index`` on disk is the one of ``key``."""
    folder = run_dir / SEGMENTS_DIR
    target = folder / f"diagram_{index:02d}.mp4"
    entry = SegmentsIndex.load(folder).diagram.get(str(index))
    return bool(entry and entry.key == key and target.exists() and sha256_file(target) == entry.sha256)


def render_diagram(
    run_dir: Path, index: int, inputs: DiagramInputs, force: bool = False, on_frame: OnFrames | None = None
) -> Segment:
    """Draw scene ``index`` into ``segments/diagram_NN.mp4``, or keep the file when nothing changed.

    Raises:
        ValueError: for an unknown scene, or a missing voice or drawing.
        RuntimeError: when FFmpeg fails.
    """
    if not 0 <= index < inputs.render.count:
        raise ValueError(f"Scène inconnue : {index} (la vidéo en a {inputs.render.count}, à partir de 0).")
    folder = run_dir / SEGMENTS_DIR
    target = folder / f"diagram_{index:02d}.mp4"
    key = inputs.key(index)
    frames, fps = inputs.render.frames[index], inputs.render.fps
    cache = SegmentsIndex.load(folder)
    if not force and is_drawn(run_dir, index, key):
        events.scene("segments", index, "reused")
        return Segment(index, target, frames, fps, True)
    events.scene("segments", index, "started", detail="schéma animé")
    _write(inputs, index, target, on_frame)
    reason = inputs.film.reasons.get(index)
    notes = [f"Image seule : {reason}."] if reason else []
    notes += inputs.film.world.blocks[index].notes if index in inputs.sources.clips else []
    if index in inputs.sources.notes:
        notes.append(inputs.sources.notes[index])
    cache.diagram[str(index)] = SegmentEntry(
        key=key,
        frames=frames,
        fps=fps,
        file=target.name,
        sha256=sha256_file(target),
        notes=notes,
    )
    cache.save(folder)
    events.scene("segments", index, "done", detail=f"{frames} images")
    return Segment(index, target, frames, fps, False)
