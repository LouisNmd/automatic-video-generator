"""The clips of a run, as written in clips/index.json."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

INDEX = "index.json"


VIDEO_SUFFIXES = (".mp4", ".mov", ".webm")


#: A provider removed by #452: old runs still name it (``ClipEntry.provider``).
SAND_AI = "sandai"


class ClipEntry(BaseModel):
    """The clip of one scene (``clips/index.json``)."""

    #: Model, prompt and key frame the clip was made from.
    key: str
    status: Literal["pending", "done", "manual"] = "pending"
    task_id: str = ""
    #: Provider of the task. An entry without it is older than WaveSpeed: Sand AI's.
    provider: str = SAND_AI
    #: Duration asked to the model (whole seconds) and real duration of the file.
    requested: int = 0
    duration: float = 0.0
    file: str = ""
    sha256: str | None = None
    prompt: str = ""
    #: Model that made the clip (``clip_models``); "" for clips made before the catalogue (the default model).
    model: str = ""
    #: Hash of the motion prompt and the key frame only: the same clip whatever the model, so a clip made
    #: with another model is kept (""  for clips made before this field).
    base: str = ""


class ClipsIndex(BaseModel):
    scenes: dict[str, ClipEntry] = Field(default_factory=dict)
    #: Scenes animated by ``animate`` / ``assemble``; None = every scene. The other scenes stay stills in the
    #: video, and their clips (paid or made by hand) are kept on disk, never deleted.
    selected: list[int] | None = None
    #: Model of a scene (scene index → catalogue id) and seconds asked for it (#161). Absent = the model of the
    #: launch (``clips.model`` or ``--model``) and ``clip_length()``; never written to ``clips.model``.
    scene_models: dict[str, str] = Field(default_factory=dict)
    scene_durations: dict[str, int] = Field(default_factory=dict)


def clip_file(output_dir: Path, index: int) -> Path | None:
    for suffix in VIDEO_SUFFIXES:
        path = output_dir / f"scene_{index:02d}{suffix}"
        if path.exists():
            return path
    return None


def set_selection(output_dir: Path, scenes: Iterable[int] | None, count: int) -> None:
    """Store which scenes are animated. Clips of the other scenes are kept, never deleted.

    Raises:
        ValueError: for a scene index outside the script.
    """
    if scenes is not None:
        scenes = sorted(set(scenes))
        outside = [i for i in scenes if not 0 <= i < count]
        if outside:
            raise ValueError(f"Scène(s) inconnue(s) : {', '.join(map(str, outside))} (le script en a {count})")
    output_dir.mkdir(parents=True, exist_ok=True)
    index = load_index(output_dir)
    index.selected = None if scenes is None else list(scenes)
    save_index(output_dir, index)


def selection(output_dir: Path) -> list[int] | None:
    """Scenes selected for animation (None = all of them)."""
    return load_index(output_dir).selected


def load_index(output_dir: Path) -> ClipsIndex:
    path = output_dir / INDEX
    return ClipsIndex.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else ClipsIndex()


def save_index(output_dir: Path, index: ClipsIndex) -> None:
    index.scenes = dict(sorted(index.scenes.items(), key=lambda kv: int(kv[0])))
    (output_dir / INDEX).write_text(index.model_dump_json(indent=2), encoding="utf-8")
