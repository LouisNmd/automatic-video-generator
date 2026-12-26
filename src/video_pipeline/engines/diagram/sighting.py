"""Where the objects and the heads are in each drawing, read by Claude (#515): ``diagram/sightings.json``.

One request for the whole video: the drawings in order, then the portraits of the cast, then the text. Every image is
brought under the size no model resizes, so that the pixels Claude gives back are those of the picture it was sent.
Nothing is read again while a drawing is the same, and a box placed by hand is never replaced.

OpenCV is imported late: the engine is also imported where no picture is read.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel

from ...connectors.claude import LLMClient
from ...core import run_state as rs
from ...core.config import Settings
from ...core.diagram_plan import Box, CharacterSighting, DiagramPlan, SceneSighting, Sheet, Sightings, Thing
from ...core.hashing import sha256_file
from ...core.prompt_files import load_system_prompt
from ...core.run_files import cast_image, scene_image

#: 27 × 48 patches of 28 pixels: 1,296 visual tokens, resized by no model.
WIDTH, HEIGHT = 756, 1344
#: Stretching a drawing this close to 9:16 to the exact size does not move a box kept in thousandths.
_NEAR = 0.03
_QUALITY = 85
_SMALLEST, _LARGEST = 0.015, 0.9
_ARTICLES = re.compile(r"^(?:(?:le|la|les|un|une|des|du|de|d|l)(?:\s+|(?<=\bl)['’]|(?<=\bd)['’]))+")


class _Box(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int


class _Thing(BaseModel):
    name: str
    box: _Box


class _Scene(BaseModel):
    index: int
    objects: list[_Thing]
    heads: list[_Box]


class _Portrait(BaseModel):
    id: str
    head: _Box


class _Sighted(BaseModel):
    scenes: list[_Scene]
    characters: list[_Portrait]


@dataclass(frozen=True)
class Picture:
    """One image to send."""

    path: Path
    #: SHA-256 of the file: the boxes are only true for these pixels.
    digest: str


@dataclass(frozen=True)
class Wanted:
    """What has to be read: scenes by number, characters by id."""

    scenes: dict[int, Picture]
    characters: dict[str, Picture]

    @property
    def count(self) -> int:
        return len(self.scenes) + len(self.characters)


def drawings_of(run_dir: Path, count: int) -> list[Picture]:
    """The drawing of every scene.

    Raises:
        ValueError: with a French message when one is missing.
    """
    found = [scene_image(run_dir / rs.VISUALS_DIR, i) for i in range(count)]
    missing = [str(i + 1) for i, path in enumerate(found) if path is None]
    if missing:
        raise ValueError(f"Schéma animé : il manque l'image de la scène {', '.join(missing)} : dessinez-la d'abord.")
    return [Picture(path, sha256_file(path)) for path in found if path is not None]


def wanted(
    run_dir: Path, drawings: Sequence[Picture], cast_ids: Sequence[str], known: Sightings, forced: Collection[int]
) -> Wanted:
    """What changed since the last reading; ``forced`` scenes are read again anyway."""
    scenes = {}
    for i, picture in enumerate(drawings):
        seen = known.scenes.get(str(i))
        if i in forced or seen is None or seen.unread or seen.drawing != picture.digest:
            scenes[i] = picture
    characters = {}
    for key in cast_ids:
        path = cast_image(run_dir / rs.VISUALS_DIR, key)
        if path is None:
            continue
        digest = sha256_file(path)
        head = known.characters.get(key)
        if head is None or head.drawing != digest:
            characters[key] = Picture(path, digest)
    return Wanted(scenes, characters)


def encoded(path: Path, *, drawing: bool) -> tuple[bytes, int, int]:
    """The JPEG sent for ``path`` and its size. A portrait is never deformed, nor is a drawing far from 9:16."""
    # NumPy and OpenCV: late, the server imports this module's caller.
    import cv2
    import numpy as np

    # The reader of pictures loads them too.
    from ..motion2d.layer import load_bgr

    image = load_bgr(path)
    height, width = image.shape[:2]
    if drawing and abs(width / height / (WIDTH / HEIGHT) - 1) <= _NEAR:
        size = (WIDTH, HEIGHT)
    else:
        ratio = min(WIDTH / width, HEIGHT / height, 1.0)
        size = (round(width * ratio), round(height * ratio))
    if size != (width, height):
        how = cv2.INTER_AREA if size[0] < width else cv2.INTER_CUBIC
        image = np.asarray(cv2.resize(image, size, interpolation=how), dtype=np.uint8)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, _QUALITY])
    if not ok:  # pragma: no cover - OpenCV always writes a valid picture
        raise ValueError(f"Image illisible : {path.name}")
    return data.tobytes(), size[0], size[1]


def names_used(sheet: Sheet) -> list[str]:
    """The objects a sheet points at."""
    nodes = [node.name for node in (sheet.left, sheet.right) if node.kind == "object"]
    return list(dict.fromkeys(name for name in [sheet.focus, *nodes] if name))


def _image_block(data: bytes) -> dict[str, Any]:
    source = {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(data).decode("ascii")}
    # Better an error than a silent resize, which would shift every box.
    return {"type": "image", "source": source, "transformations": {"oversized_image": "error"}}


def _clean_name(name: str) -> str | None:
    cleaned = _ARTICLES.sub("", " ".join(name.lower().split())).strip(" .,;:!?«»\"'")
    return cleaned if 1 <= len(cleaned.split()) <= 3 else None


def _box(found: _Box, size: tuple[int, int], what: str) -> Box | None:
    """A box in pixels of the sent image, in thousandths; None (logged) when it cannot be one."""
    width, height = size
    across = sorted(min(max(v, 0), width) for v in (found.x1, found.x2))
    down = sorted(min(max(v, 0), height) for v in (found.y1, found.y2))
    wide, tall = (across[1] - across[0]) / width, (down[1] - down[0]) / height
    if wide < _SMALLEST or tall < _SMALLEST or (wide > _LARGEST and tall > _LARGEST):
        logger.warning(f"Repérage : {what} écarté, cadre de {wide:.0%} × {tall:.0%} de l'image")
        return None
    x1, x2 = (round(v / width * 1000) for v in across)
    y1, y2 = (round(v / height * 1000) for v in down)
    return x1, y1, x2, y2


def _area(box: Box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _scene(found: _Scene, picture: Picture, size: tuple[int, int], before: SceneSighting | None) -> SceneSighting:
    objects: dict[str, Thing] = {}
    for thing in found.objects:
        name = _clean_name(thing.name)
        if name is None:
            logger.warning(f"Repérage, scène {found.index + 1} : nom « {thing.name} » écarté (1 à 3 mots)")
            continue
        box = _box(thing.box, size, f"« {name} » (scène {found.index + 1})")
        if box and (name not in objects or _area(box) > _area(objects[name].box)):
            objects[name] = Thing(name=name, box=box)
    kept = list(objects.values())[:3]
    previous: list[Thing] = []
    if before is not None:
        hand = [thing for thing in before.objects if thing.by == "hand"]
        if before.drawing == picture.digest:
            kept = hand + [thing for thing in kept if thing.name not in {h.name for h in hand}]
            previous = before.previous
        else:  # placed on another drawing: never lost, to be confirmed
            previous = hand + [thing for thing in before.previous if thing.name not in {h.name for h in hand}]
    heads = [box for head in found.heads if (box := _box(head, size, f"une tête (scène {found.index + 1})"))]
    largest = sorted(heads, key=_area, reverse=True)[:4]
    return SceneSighting(drawing=picture.digest, objects=kept, heads=largest, previous=previous)


def sight(
    settings: Settings,
    todo: Wanted,
    texts: Sequence[str],
    names: dict[str, str],
    plan: DiagramPlan,
    known: Sightings,
    llm: LLMClient | None = None,
) -> Sightings:
    """``known`` with what Claude read in the pictures of ``todo``; unchanged, without a call, when there is none."""
    if not todo.count:
        return known
    content: list[dict[str, Any]] = []
    sizes: dict[int | str, tuple[int, int]] = {}
    for i, picture in sorted(todo.scenes.items()):
        data, width, height = encoded(picture.path, drawing=True)
        sizes[i] = width, height
        label = f"Scène {i} : « {texts[i]} »"
        expected = names_used(plan.sheet(i))
        if expected:
            label += f" (noms attendus : {', '.join(expected)})"
        if (width, height) != (WIDTH, HEIGHT):
            label += f" (ce dessin fait {width} × {height} pixels)"
        content += [{"type": "text", "text": label}, _image_block(data)]
    for key, picture in todo.characters.items():
        data, width, height = encoded(picture.path, drawing=False)
        sizes[key] = width, height
        label = f"Portrait : {key} ({names.get(key, key)}), {width} × {height} pixels"
        content += [{"type": "text", "text": label}, _image_block(data)]
    content.append({"type": "text", "text": "Donne les cadres de chaque scène et la tête de chaque portrait."})
    system = load_system_prompt("diagram_sighting_system.txt")
    system = system.replace("{width}", str(WIDTH)).replace("{height}", str(HEIGHT))
    budget = max(settings.llm.max_tokens, 12_000 + 300 * todo.count)
    answer = (llm or LLMClient(settings)).parse(system, content, _Sighted, max_tokens=budget)

    result = known.model_copy(deep=True)
    for scene in answer.scenes:
        if scene.index in todo.scenes:
            key = str(scene.index)
            result.scenes[key] = _scene(scene, todo.scenes[scene.index], sizes[scene.index], known.scenes.get(key))
    for portrait in answer.characters:
        if portrait.id in todo.characters:
            head = _box(portrait.head, sizes[portrait.id], f"la tête du portrait {portrait.id}")
            if head:
                result.characters[portrait.id] = CharacterSighting(
                    drawing=todo.characters[portrait.id].digest, head=head
                )
    unread = [str(i + 1) for i in todo.scenes if not any(s.index == i for s in answer.scenes)]
    if unread:
        logger.warning(f"Repérage : rien reçu pour la scène {', '.join(unread)}, elle sera redemandée")
    return result
