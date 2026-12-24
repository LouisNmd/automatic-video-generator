"""Choice of the 2D recipe (« plan type ») of a scene (#178).

Claude does not choose a style: it *describes* each scene with closed lists (``script_models.Staging``) and
**a fixed table** deduces the recipe here. Pure functions: no setting, no chance, no network. The recipe is never
written in ``script.json`` — it is recomputed — and a hand-made choice is a per-scene setting of the app (#181).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from .script_models import Staging

__all__ = ["MAX_IN_A_ROW", "RECIPE_LABELS", "Recipe", "candidates", "plan_recipes", "reason"]

#: The recipes the engine plays (#180), in the order of the table.
Recipe = Literal["living_set", "living_scene", "lit_character", "lit_object"]

#: French labels for the app (identifiers stay in English in the code).
RECIPE_LABELS: dict[str, str] = {
    "living_set": "Décor vivant",
    "living_scene": "Décor vivant avec personnage",
    "lit_character": "Personnage éclairé",
    "lit_object": "Objet éclairé",
}

#: Never more than this many times in a row the same recipe: a video of one subject must not look the same.
MAX_IN_A_ROW = 2


def candidates(staging: Staging) -> list[Recipe]:
    """The recipes that fit the description, best first (the second choice serves the variety rule)."""
    if staging.subject == "object":
        return ["lit_object"]
    if staging.subject == "scenery":
        return ["living_set"]
    if staging.subject == "group":
        return ["living_scene", "lit_character"]
    return ["lit_character", "living_scene"]


def plan_recipes(scenes: Sequence[Staging | None]) -> list[Recipe | None]:
    """First possible choice for every scene, never more than ``MAX_IN_A_ROW`` times in a row the same recipe.

    When the first choice would come back too often the next one is taken; with no next choice the first is kept.
    A scene without description (a script written before the engine) gets ``None`` and breaks the run.
    """
    chosen: list[Recipe | None] = []
    for staging in scenes:
        if staging is None:
            chosen.append(None)
            continue
        options = candidates(staging)
        recent = chosen[-MAX_IN_A_ROW:]
        free = [r for r in options if len(recent) < MAX_IN_A_ROW or recent != [r] * MAX_IN_A_ROW]
        if chosen and chosen[-1] == "living_scene":
            free = [r for r in free if r != "living_scene"]  # never twice in a row (#290)
        chosen.append((free or options)[0])
    return chosen


def reason(staging: Staging, recipe: Recipe) -> str:
    """Why this recipe, in French, for the app (« personnage : personnage éclairé »)."""
    why = {"object": "objet", "scenery": "décor seul", "group": "groupe", "character": "personnage"}[staging.subject]
    text = f"{why} : {RECIPE_LABELS[recipe].lower()}"
    if recipe != candidates(staging)[0]:
        text += " (deuxième choix : le premier serait revenu plus de deux fois de suite)"
    return text
