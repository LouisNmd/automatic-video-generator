"""Stand-in drawings for the three stories of the « schéma animé » (#512), made by code at the places of the
sightings: no image is added to the repository. Ported from the reference prototype (``dessins_test.py``)."""

from __future__ import annotations

import json
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from video_pipeline.core.diagram_check import usable
from video_pipeline.core.diagram_plan import DiagramPlan, Sheet, Sightings
from video_pipeline.core.timeline import Timeline
from video_pipeline.engines.diagram.block import BlockInputs, CastMember

DIAGRAM = Path(__file__).parent / "diagram"
INK = (32, 23, 27)
#: BGR, close to the real drawings.
TONES = {"newton": (58, 74, 108), "darwin": (92, 66, 44), "tartaglia": (84, 128, 190)}
THEMES = {"nuit": "night", "papier": "paper", "brique": "brick"}


def _colour(name: str, k: int = 0) -> tuple[int, int, int]:
    seed = zlib.crc32(f"{name}{k}".encode())
    blue, green, red = (int(90 + (seed >> (8 * i)) % 150) for i in range(3))
    return blue, green, red


def _head(image: Any, box: Sequence[int], name: str) -> None:
    x0, y0, x1, y1 = box
    centre, radius = ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2)
    (cx, cy), (rx, ry) = centre, radius
    body = np.array([(cx - 2 * rx, image.shape[0]), (cx - rx, y1), (cx + rx, y1), (cx + 2 * rx, image.shape[0])])
    cv2.fillPoly(image, [body], _colour(name, 1), cv2.LINE_AA)
    cv2.polylines(image, [body], True, INK, 8, cv2.LINE_AA)
    cv2.ellipse(image, centre, radius, 0, 0, 360, (150, 190, 235), -1, cv2.LINE_AA)
    cv2.ellipse(image, centre, radius, 0, 0, 360, INK, 9, cv2.LINE_AA)
    for side in (-1, 1):
        cv2.circle(image, (cx + side * rx // 3, cy - ry // 8), max(6, rx // 9), INK, -1, cv2.LINE_AA)
    cv2.line(image, (cx - rx // 3, cy + ry // 2), (cx + rx // 3, cy + ry // 2), INK, 9, cv2.LINE_AA)


def _thing(image: Any, box: Sequence[int], name: str) -> None:
    """A disc, a diamond or a rectangle by its name: enough to be cut out, or not."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    shape = zlib.crc32(name.encode()) % 3
    if shape == 0:
        points = cv2.ellipse2Poly((cx, cy), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 6)
    elif shape == 1:
        points = np.array([(cx, y0), (x1, cy), (cx, y1), (x0, cy)])
    else:
        points = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    cv2.fillPoly(image, [points], _colour(name), cv2.LINE_AA)
    cv2.polylines(image, [points], True, INK, 10, cv2.LINE_AA)


def _scenery(tone: tuple[int, int, int], seed: int) -> Any:
    width, height = 1080, 1920
    random = np.random.default_rng(seed)
    image = np.full((height, width, 3), tone, np.uint8)
    floor = int(height * random.uniform(0.62, 0.8))
    image[floor:] = (np.array(tone) * 0.7).astype(np.uint8)
    for _ in range(5):
        x, y = int(random.uniform(0, width)), int(random.uniform(0, floor))
        side, shade = int(random.uniform(90, 260)), random.uniform(0.75, 1.25)
        corner = (x + side, y + int(side * 1.4))
        cv2.rectangle(image, (x, y), corner, tuple(int(min(255, v * shade)) for v in tone), -1)
        cv2.rectangle(image, (x, y), corner, INK, 5, cv2.LINE_AA)
    cv2.line(image, (0, floor), (width, floor), INK, 7, cv2.LINE_AA)
    return image


def _pixels(box: Sequence[int]) -> list[int]:
    return [round(v * s / 1000) for v, s in zip(box, (1080, 1920, 1080, 1920), strict=True)]


class Story:
    """One of the three stories, with its drawings and what the reference prototype measured."""

    def __init__(self, name: str) -> None:
        folder = DIAGRAM / name

        def read(file: str) -> Any:
            return json.loads((folder / file).read_text(encoding="utf-8"))

        script = read("script.json")
        self.scenes = script["scenes"]
        self.expected = read("expected.json")
        self.plan = DiagramPlan.model_validate(read("plan.json"))
        self.sightings = Sightings.model_validate(read("sightings.json"))
        self.timeline = Timeline.load(folder / "timeline.json")
        names = {c["id"]: c["name"].split()[-1].upper() for c in script.get("cast", [])}
        self.cast = {}
        for key, character in self.sightings.characters.items():
            image = _scenery(TONES[name], zlib.crc32(key.encode()))
            _head(image, _pixels(character.head), key)
            self.cast[key] = CastMember(image, character.head, names.get(key, ""))
        self.drawings = []
        for i in range(len(self.scenes)):
            image = _scenery(TONES[name], zlib.crc32(f"{name}{i}".encode()))
            seen = self.sightings.scene(i)
            for head in seen.heads:
                _head(image, _pixels(head), name)
            for thing in seen.objects:
                _thing(image, _pixels(thing.box), thing.name)
            self.drawings.append(image)
        cast_ids = list(names)
        assert usable(self.plan, self.scenes, self.timeline, self.sightings, cast_ids)[1] == {}

    def belief_of(self, sheet: Sheet) -> Sheet | None:
        sheets = (entry.sheet for entry in self.plan.scenes.values())
        return next((s for s in sheets if s.figure == "belief" and s.belief == sheet.belief), None)

    def inputs(self, i: int) -> BlockInputs:
        timing = self.timeline.scenes[i]
        last = i == len(self.scenes) - 1
        sheet = self.plan.sheet(i)
        return BlockInputs(
            index=i,
            sheet=sheet,
            sighting=self.sightings.scene(i),
            drawing=self.drawings[i],
            timing=timing,
            start=timing.start,
            end=timing.start + timing.duration if last else self.timeline.scenes[i + 1].start,
            captions_top=self.expected["scenes"][i]["bas_sous_titres"],
            theme=THEMES[self.expected["theme"]],
            belief=self.belief_of(sheet) if sheet.figure == "verdict" else None,
            cast=self.cast,
            dived_into=str(i) in self.expected["plongees"],
        )
