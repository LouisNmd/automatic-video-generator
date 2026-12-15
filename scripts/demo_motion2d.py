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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import test_layers_drawings as d
from video_pipeline.layers import marks
from video_pipeline.motion2d.recipes import RECIPES, SceneInputs, renderer
from video_pipeline.motion2d.table import CANVAS
from video_pipeline.motion2d.writer import FrameWriter

FPS, FRAMES, TRIGGER = 30, 120, 1.8


def drawings(recipe: str) -> tuple[dict[str, object], dict[str, object]]:
    decor = d.decor()
    base: dict[str, object] = {"decor": decor}
    found: dict[str, object] = {}
    if recipe == "crossing":
        base["walker"] = d.walker()
    elif recipe == "entrance":
        base["profile"] = d.walker()
    elif recipe == "presence":
        base["standing"] = d.standing()
    elif recipe == "crowd":
        base.update(crowd_far=d.crowd_row(), crowd_near=d.crowd_row(), standing=d.standing())
    elif recipe == "closeup":
        base.update(face=d.face(), face_closed=d.face(False))
        found["face"] = marks.face_marks(d.face(), d.face(False), False)
    elif recipe == "gesture":
        base.update(decor_object=d.decor_with(), hand=d.hand(True), hand_open=d.hand(False))
        found["hand"] = marks.gesture_marks(d.hand(True), d.hand(False), d.decor(), d.decor_with())
    return base, found


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "demo-2d")
    out.mkdir(parents=True, exist_ok=True)
    for recipe, opening in [(r, o) for r in RECIPES for o in (False, True)]:
        images, found = drawings(recipe)
        name = f"ouverture-{recipe}" if opening else recipe
        text = "a snowy village street" if recipe == "living_set" else ""
        setup = SceneInputs(
            recipe=recipe,
            framing="close_up" if recipe == "closeup" else "medium",
            frames=FRAMES,
            fps=FPS,
            trigger=TRIGGER,
            images=images,  # type: ignore[arg-type]
            marks=found,  # type: ignore[arg-type]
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
