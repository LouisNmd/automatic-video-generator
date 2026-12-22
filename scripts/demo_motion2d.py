"""Une vidéo de démonstration de chaque plan type du moteur 2D (#180), faite avec des dessins générés par code.

Usage : ``python scripts/demo_motion2d.py DOSSIER`` écrit ``DOSSIER/<plan type>.mp4`` (540 × 960, 30 images/s, 4 s).
Pour chaque plan type, un second fichier ``DOSSIER/ouverture-<plan type>.mp4`` montre la même scène **en première
scène de la vidéo** (#191) : l'action est déjà en cours à la première image (sans bruitage : la démonstration est
muette).
Aucun appel d'API, aucun fichier de Louis : les dessins sont ceux des tests (``tests/test_layers_drawings.py``). Ce
sont des silhouettes simples : elles montrent le **mouvement** (pas des dessins de Louis, qu'il juge lui-même avant
la fusion). Le rendu est celui du moteur, sans réglage propre à la démonstration.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import test_layers_drawings as d
from video_pipeline.motion2d.recipes import RECIPES, SceneInputs, renderer
from video_pipeline.motion2d.table import CANVAS
from video_pipeline.motion2d.writer import FrameWriter

FPS, FRAMES, TRIGGER = 30, 120, 1.8


def drawings(recipe: str) -> dict[str, object]:
    if recipe in ("living_scene", "lit_object"):
        return {"scene" if recipe == "living_scene" else recipe: d.decor()}
    base: dict[str, object] = {"decor": d.decor()}
    if recipe == "entrance":
        base["profile"] = d.standing()
    elif recipe == "presence":
        base["standing"] = d.standing()
    return base


def beam_room() -> object:
    """A dark room crossed by one ray of light, to watch the beam of #380."""
    room = np.full((1920, 1080, 3), (48, 52, 60), np.uint8)
    cv2.rectangle(room, (0, 1450), (1080, 1920), (40, 55, 80), -1)
    yy, xx = np.mgrid[0:1920, 0:1080].astype(np.float32)
    along, across = (xx - 616 - (yy - 776)) * 0.707, (xx - 616 + (yy - 776)) * 0.707
    ray = np.clip((60 - np.abs(across)) / 18 + 0.5, 0, 1) * np.clip((500 - np.abs(along)) / 80, 0, 1)
    return np.clip(room + ray[..., None] * np.array([56, 66, 70]), 0, 255).astype(np.uint8)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "demo-2d")
    out.mkdir(parents=True, exist_ok=True)
    runs = [(r, o, "") for r in RECIPES for o in (False, True)]
    runs += [("living_set", False, "a rainy street"), ("living_set", False, "a room, a beam of light")]
    for recipe, opening, weather in runs:
        images = drawings(recipe)
        if "beam" in weather:
            images = {"decor": beam_room()}
        name = "faisceau" if "beam" in weather else "pluie" if weather else f"ouverture-{recipe}" if opening else recipe
        text = weather or ("a snowy village street" if recipe in ("living_set", "living_scene") else "")
        setup = SceneInputs(
            recipe=recipe,
            framing="medium",
            frames=FRAMES,
            fps=FPS,
            trigger=TRIGGER,
            images=images,  # type: ignore[arg-type]
            decor_text=text,
            opening=opening,
        )
        frame = renderer(setup)
        with FrameWriter(out / f"{name}.mp4", CANVAS, FPS, FRAMES) as writer:
            for i in range(FRAMES):
                writer.write(cv2.resize(frame(i), (CANVAS.width, CANVAS.height)))
        print(f"{name}.mp4")


if __name__ == "__main__":
    main()
