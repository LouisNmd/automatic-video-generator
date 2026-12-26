"""Whether the preview of a scene still shows what the scene is (#378).

At the end of a preview, the facts of **that scene** are hashed into ``segments/previews.json``; a page load
computes the same hash again and compares. The same function writes and reads, so that a fact cannot be forgotten
on one side. Only what this scene shows or plays counts: files common to the whole video (choices of the 2D engine,
layers index, montage, sounds) are read for the entry of this scene alone. Going back to a previous choice gives
the previous hash: the preview is valid again.

The real effects of a scene on another one stay: a slide shows the end of the scene before, the automatic camera
depends on the position, and a new voice moves every scene. Music and the selection of other scenes do not count.

Called for every scene at every page load: no NumPy, no OpenCV, no image decoded. File contents are hashed once per
(path, size, date), the files common to the scenes are read once per :class:`PreviewState`.

A preview made before this file existed has no entry: the old rule (file dates) holds until it is rendered again.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

from ...connectors.ffmpeg import probe_duration
from ...core import ambience_index
from ...core import run_state as rs
from ...core.assembly_options import AssemblyOptions
from ...core.beam_place import beam_path
from ...core.camera import plan_camera_2d, scene_depth, scene_move
from ...core.clip_index import clip_file
from ...core.config import Settings
from ...core.diagram_plan import plan_path, sightings_path
from ...core.drawings import INDEX, LAYERS_DIR, LayersIndex, marks_path
from ...core.files import write_json_atomic
from ...core.hashing import sha256_file, sha256_json
from ...core.local_models import METHOD_VERSION, models_available
from ...core.run_files import cast_image, scene_image
from ...core.scene2d_choices import CHOICES, choice_of
from ...core.segments import SEGMENT_CRF, SEGMENT_PRESET, SEGMENTS_DIR, RenderInputs, SegmentsIndex
from ..diagram import ENGINE_VERSION as DIAGRAM_VERSION
from ..motion2d import ENGINE_VERSION
from ..motion2d.playable import playable
from ..sound import ambience
from .assembler import Assembler
from .inputs import load_inputs, video_chain

__all__ = ["PREVIEWS", "PreviewState"]

PREVIEWS = "previews.json"


@lru_cache(maxsize=4096)
def _hash_of(path: str, _size: int, _mtime: int) -> str:
    return sha256_file(Path(path))


@lru_cache(maxsize=1024)
def _duration_of(path: str, _size: int, _mtime: int) -> float:
    return probe_duration(Path(path))


def _content(path: Path | None) -> str | None:
    """The hash of a file, or None when there is none."""
    if path is None or not path.is_file():
        return None
    stat = path.stat()
    return _hash_of(str(path), stat.st_size, stat.st_mtime_ns)


def _clip_duration(path: Path) -> float:
    stat = path.stat()
    return _duration_of(str(path), stat.st_size, stat.st_mtime_ns)


class PreviewState:
    """The previews of one run: record the hash of a new one, say which ones are stale."""

    def __init__(self, settings: Settings, run_dir: Path) -> None:
        self.settings = settings
        self.run_dir = run_dir
        self.visuals = run_dir / rs.VISUALS_DIR
        self.folder = run_dir / SEGMENTS_DIR

    @cached_property
    def _inputs(self) -> RenderInputs:
        return load_inputs(self.settings, self.run_dir)

    @cached_property
    def _script(self) -> dict[str, Any]:
        script = json.loads((self.run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        return script if isinstance(script, dict) else {}

    @cached_property
    def _layers(self) -> LayersIndex:
        try:
            raw = (self.visuals / LAYERS_DIR / INDEX).read_text(encoding="utf-8")
            return LayersIndex.model_validate_json(raw)
        except (OSError, ValueError):
            return LayersIndex()

    @cached_property
    def _sounds(self) -> dict[int, tuple[Path, ambience_index.Entry]]:
        return ambience.used(self.run_dir)

    @cached_property
    def _recorded(self) -> dict[str, str]:
        try:
            found = json.loads((self.folder / PREVIEWS).read_text(encoding="utf-8"))["scenes"]
            return {str(k): str(v) for k, v in found.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def _picture(self, index: int) -> list[Any]:
        """What the pixels of the segment of one scene are made of (still image, clip or 2D drawings)."""
        inputs = self._inputs
        clip = inputs.clips[index]
        source = clip if clip is not None else inputs.visuals[index]
        chain, _ = video_chain(Assembler(self.settings), inputs, index, _clip_duration)
        scenes = self._script.get("scenes") or []
        scene = scenes[index] if index < len(scenes) else {}
        shown = (scene.get("shot") or {}).get("characters") or []
        parts: list[Any] = [
            inputs.frames[index],
            inputs.timeline.scenes[index].model_dump(mode="json"),  # word timings place the captions
            clip is None,
            _content(source),
            chain,  # image or clip fitting, camera, flash
            scene.get("staging"),
            list(shown),
        ]
        if clip is None:  # a clip wins over the 2D engine
            parts.append(choice_of(self.visuals, index).model_dump(mode="json"))
            parts.append(self._drawings(index))
            if playable(self._layers, index, self.visuals / LAYERS_DIR) is not None:  # its own camera (#409)
                fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
                move = scene_move(self.settings, index, fx.camera_move if fx else None)
                camera = plan_camera_2d(self.settings, inputs.frames[index], move)
                depth = scene_depth(self.settings, inputs.effects.depth.get(index), move)
                if depth is not None:
                    parts.append(["depth", depth, METHOD_VERSION, move])
                elif camera.moves:
                    parts.append(["camera2d", camera.move, camera.amplitude])
                flat = (inputs.effects.depth.get(index) or self.settings.assembler.motion2d_depth) == "flat"
                if depth is None and not flat and models_available():  # the light of a flame reads it (#474)
                    parts.append(["glow_depth", METHOD_VERSION])
        return parts

    def _drawings(self, index: int) -> list[Any] | None:
        """The entry of the scene in the layers index, its drawings and their marks."""
        mine = self._layers.scenes.get(str(index))
        if mine is None:
            return None
        folder = self.visuals / LAYERS_DIR
        found: list[Any] = [mine.model_dump(mode="json")]
        for layer_id in mine.layers:
            entry = self._layers.layers.get(layer_id)
            if entry is None:
                continue
            found.append([entry.kind, entry.file, _content(folder / entry.file), _content(marks_path(folder, entry))])
            if (placed := beam_path(folder, entry.file)).is_file():
                found.append(_content(placed))
        return found

    @cached_property
    def _diagram(self) -> list[Any]:
        """What a scene of the « schéma animé » may show: every drawing and the whole plan (#513).

        More than the exact list of the segment key, which needs the geometry of the world (NumPy): a preview stale a
        little too often is better than a wrong one.
        """
        count = self._inputs.count
        cast = self._script.get("cast") or []
        return [
            DIAGRAM_VERSION,
            _content(plan_path(self.run_dir)),
            _content(sightings_path(self.run_dir)),
            self._inputs.timeline.model_dump(mode="json"),
            [_content(scene_image(self.visuals, i)) for i in range(count)],
            [[c.get("id"), c.get("name"), _content(cast_image(self.visuals, str(c.get("id"))))] for c in cast],
            _content(self.run_dir / rs.CAPTIONS),
            [scene.get("text") for scene in self._script.get("scenes") or []],
            [self._moving(i) for i in range(count)],
        ]

    def _moving(self, index: int) -> list[Any]:
        """What makes the picture of a scene move inside its frame: its clip, or its 2D drawings and choices."""
        cfg = self.settings.assembler
        clip = self._inputs.clips[index]
        if clip is not None:
            return [_content(clip), self.settings.clips.min_speed]
        drawings = self._drawings(index)
        if drawings is None:
            return []
        chosen = choice_of(self.visuals, index).model_dump(mode="json")
        depth = self._inputs.effects.depth.get(index) or cfg.motion2d_depth
        return [ENGINE_VERSION, chosen, drawings, depth, models_available()]

    def _diagram_fingerprint(self, index: int) -> list[Any]:
        cfg = self.settings.assembler
        sound = self._sounds.get(index)
        return [
            "diagram",
            [SEGMENT_CRF, SEGMENT_PRESET, cfg.fps, cfg.size],
            [cfg.voice_volume, cfg.ambience.model_dump(mode="json")],
            _content(self.run_dir / rs.VOICE),
            index,
            self._diagram,
            None if sound is None else [_content(sound[0]), sound[1].secondes],
        ]

    def fingerprint(self, index: int) -> str | None:
        """The hash of everything the preview of scene ``index`` shows and plays; None when it cannot be told."""
        try:
            inputs = self._inputs
            if not 0 <= index < inputs.count:
                return None
            cfg = self.settings.assembler
            if cfg.montage == "diagram":
                found = self._diagram_fingerprint(index)
                return sha256_json(found, ensure_ascii=True, sort_keys=True, default=str)[:16]
            sound = self._sounds.get(index)
            fx = inputs.effects.scenes[index] if index < len(inputs.effects.scenes) else None
            parts: list[Any] = [
                ENGINE_VERSION,
                [SEGMENT_CRF, SEGMENT_PRESET, cfg.fps, cfg.size, self.settings.clips.min_speed],
                [self.settings.visuals.fit, self.settings.visuals.blur_above_ratio, cfg.ken_burns],
                [cfg.voice_volume, cfg.ambience.model_dump(mode="json"), cfg.ducking.model_dump(mode="json")],
                _content(self.run_dir / rs.VOICE),
                sum(inputs.frames[:index]),  # where its slice of the voice starts
                self._picture(index),
                None if fx is None else asdict(fx),
                None if sound is None else [_content(sound[0]), sound[1].secondes],
            ]
            if index and fx is not None and fx.transition:  # the slide shows the end of the scene before
                parts.append([cfg.transition_frames, self._picture(index - 1)])
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            RuntimeError,
            subprocess.SubprocessError,
        ):
            return None
        return sha256_json(parts, ensure_ascii=True, sort_keys=True, default=str)[:16]

    @cached_property
    def _segments(self) -> SegmentsIndex:
        return SegmentsIndex.load(self.folder)

    def notes(self, index: int) -> list[str]:
        """What the last 2D render of the scene had to say, as long as the scene is still what was rendered."""
        entry = self._segments.scenes.get(str(index))
        if entry is None or not entry.notes or entry.seen != self.fingerprint(index):
            return []
        return entry.notes

    def record(self, index: int) -> None:
        """Remember what the preview just made shows."""
        found = self.fingerprint(index)
        recorded = dict(self._recorded)
        if found is None:
            recorded.pop(str(index), None)
        else:
            recorded[str(index)] = found
        self.folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.folder / PREVIEWS, {"scenes": recorded})
        self.__dict__.pop("_recorded", None)

    def stale(self, index: int) -> bool:
        """Whether there is a preview of the scene and it shows something else than the scene now (#288)."""
        preview = self.folder / f"preview_{index:02d}.mp4"
        if not preview.is_file():
            return False
        recorded = self._recorded.get(str(index))
        if recorded is None:
            return self._newer_than(preview, index)
        return self.fingerprint(index) != recorded

    def _newer_than(self, preview: Path, index: int) -> bool:
        """The rule of a preview made without a fingerprint: a file it depends on is newer than it."""
        sources = [
            scene_image(self.visuals, index),
            clip_file(self.run_dir / rs.CLIPS_DIR, index),
            self.run_dir / rs.VOICE,
            self.run_dir / rs.TIMELINE,
            self.run_dir / rs.ASSEMBLY,
            self.run_dir / rs.AMBIENCE,
            self.visuals / LAYERS_DIR / CHOICES,
        ]
        mine = self._layers.scenes.get(str(index))
        if mine is not None:
            folder = self.visuals / LAYERS_DIR
            sources.append(folder / INDEX)
            sources += [folder / self._layers.layers[i].file for i in mine.layers if i in self._layers.layers]
        if index and index in (AssemblyOptions.load(self.run_dir).transition_scenes or []):
            previous = index - 1
            sources += [scene_image(self.visuals, previous), clip_file(self.run_dir / rs.CLIPS_DIR, previous)]
        made = preview.stat().st_mtime_ns
        return any(path is not None and path.is_file() and path.stat().st_mtime_ns > made for path in sources)
