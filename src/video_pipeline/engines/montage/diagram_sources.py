"""Where the moving pictures of the diagram come from: the segments of the scenes, without their camera (#514).

A 2D scene and a clip are rendered by ``scene_render`` as for the classic montage, but still: the camera of the
diagram does the moving, and two cameras one inside the other make people seasick. Each scene is rendered only when
a frame that shows it is needed, and its first and last images are kept beside it, in ``segments/sources``: a
neighbour never needs the whole animation of another scene.

This module loads NumPy and OpenCV: import it late.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
from loguru import logger

from ...connectors import ffmpeg as ffmpeg_runner
from ...core.config import Settings
from ...core.hashing import sha256_file
from ...core.segments import SEGMENTS_DIR, Effects, RenderInputs, SceneEffects, Segment, SegmentsIndex
from ..diagram.arrays import Image
from ..diagram.camera import HEIGHT, WIDTH
from ..motion2d.layer import load_bgr
from ..motion2d.render import is_2d

#: ``scene_render.render_scene``: (settings, run, scene, inputs, folder=…) → its segment.
Draw = Callable[..., Segment]


def still_frame_inputs(settings: Settings, inputs: RenderInputs) -> tuple[Settings, RenderInputs]:
    """The same video with nothing that moves the frame: no camera, punch-in, flash nor slide.

    The depth of the 2D scenes is left as it is: the glow of the flames reads it (#474).
    """
    punch = settings.assembler.punch_in.model_copy(update={"enabled": False})
    assembler = settings.assembler.model_copy(update={"punch_in": punch})
    scenes = [SceneEffects(camera_move="none") for _ in range(inputs.count)]
    effects = Effects(scenes=scenes, depth=inputs.effects.depth)
    return settings.model_copy(update={"assembler": assembler}), replace(inputs, effects=effects)


class _Reader:
    """The images of one segment, read in order; going back further than one image starts again."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.frames: Iterator[bytes] | None = None
        #: The last two images read, by number.
        self.kept: dict[int, Image] = {}
        self.position = 0

    def read(self, k: int) -> Image | None:
        if k not in self.kept:
            if self.frames is None or k < self.position:
                self.close()
                self.frames, self.position = ffmpeg_runner.frames(self.path, (WIDTH, HEIGHT)), 0
            while self.position <= k:
                data = next(self.frames, None)
                if data is None:  # shorter than expected: its last image is held
                    return self.kept[max(self.kept)] if self.kept else None
                image = np.frombuffer(data, np.uint8).reshape(HEIGHT, WIDTH, 3)
                self.kept = {**dict(list(self.kept.items())[-1:]), self.position: image}
                self.position += 1
        return self.kept[k]

    def close(self) -> None:
        close = getattr(self.frames, "close", None)
        if close is not None:
            close()
        self.frames = None
        self.kept = {}


class Sources:
    """The moving pictures of one video."""

    def __init__(self, settings: Settings, run_dir: Path, inputs: RenderInputs, draw: Draw) -> None:
        self.draw = draw
        self.run_dir = run_dir
        self.folder = run_dir / SEGMENTS_DIR / "sources"
        self.settings, self.inputs = still_frame_inputs(settings, inputs)
        self.clips = frozenset(i for i, clip in enumerate(inputs.clips) if clip is not None)
        #: The scenes that move: a clip, or drawings of the 2D engine.
        self.animated = self.clips | {
            i for i in range(inputs.count) if i not in self.clips and is_2d(run_dir, i, False)
        }
        #: By scene, why it stays still (French).
        self.notes: dict[int, str] = {}
        self._segments: dict[int, tuple[Path, str] | None] = {}
        self._readers: dict[int, _Reader] = {}

    def segment(self, index: int) -> tuple[Path, str] | None:
        """The still segment of an animated scene and its hash, rendered at the first need; None if it cannot be."""
        if index not in self._segments:
            try:
                made = self.draw(self.settings, self.run_dir, index, self.inputs, folder=self.folder)
                self._segments[index] = (made.path, sha256_file(made.path))
            except (OSError, ValueError, RuntimeError) as e:
                logger.warning(f"Scène {index + 1} : animation indisponible, image fixe ({e})")
                self.notes[index] = f"Animation indisponible, image fixe : {e}"
                self._segments[index] = None
        return self._segments[index]

    def end_image(self, index: int, last: bool) -> Path | None:
        """``segments/sources/first_NN.png`` or ``last_NN.png``, made again when the segment changed."""
        made = self.segment(index)
        if made is None:
            return None
        path, digest = made
        folder = self.folder
        name = f"{'last' if last else 'first'}_{index:02d}.png"
        target = folder / name
        cache = SegmentsIndex.load(folder)
        if cache.ends.get(name) != digest or not target.is_file():
            number = self.inputs.frames[index] - 1 if last else 0
            try:
                ffmpeg_runner.frame_at(path, number, target, (WIDTH, HEIGHT))
            except RuntimeError as e:
                logger.warning(f"Scène {index + 1} : {e}")
                return None
            cache.ends[name] = digest
            cache.save(folder)
        return target

    def read(self, index: int, k: int) -> Image | None:
        """Image ``k`` of the animation of a scene; its two ends come from the pictures kept."""
        count = self.inputs.frames[index]
        if k == 0 or k == count - 1:
            path = self.end_image(index, last=k > 0)
            return None if path is None else load_bgr(path)
        made = self.segment(index)
        if made is None:
            return None
        if index not in self._readers:
            self._readers[index] = _Reader(made[0])
        return self._readers[index].read(k)

    def close(self) -> None:
        """Stop the FFmpeg processes left reading."""
        for reader in self._readers.values():
            reader.close()
        self._readers = {}
