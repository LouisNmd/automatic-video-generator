"""Choice of the 2D recipe (« plan type ») of a scene, and the timing of its trigger word (#178).

Claude does not choose a style: it *describes* each scene with closed lists (``script_models.Staging``) and
**a fixed table** deduces the recipe here. Pure functions: no setting, no chance, no network. The recipe is never
written in ``script.json`` — it is recomputed — and a hand-made choice is a per-scene setting of the app (#181).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from .effects import find_emphasis
from .script_models import Staging
from .timeline import SceneTiming

__all__ = [
    "ARRIVAL_LEAD",
    "MAX_IN_A_ROW",
    "RECIPE_LABELS",
    "RETIRED",
    "Recipe",
    "candidates",
    "plan_recipes",
    "reason",
    "timing_problems",
    "trigger_instant",
]

#: The recipes the engine plays (#180), in the order of the table.
Recipe = Literal["entrance", "living_set", "living_scene", "presence"]

#: Plan types removed in #296, and the one that now plays a scene that had asked for them. Applied when a choice or an
#: old drawing index is read, never written back: a later version could give the plan again.
RETIRED: dict[str, Recipe] = {"crowd": "living_scene", "crossing": "entrance", "closeup": "presence"}

#: French labels for the app (identifiers stay in English in the code).
RECIPE_LABELS: dict[str, str] = {
    "entrance": "Entrée en scène",
    "living_set": "Décor vivant",
    "living_scene": "Décor vivant avec personnage",
    "presence": "Présence",
}

#: Never more than this many times in a row the same recipe: a video of one subject must not look the same.
MAX_IN_A_ROW = 2

#: Time the recipe needs around the trigger word (seconds), to be refined with the render of #180.
ARRIVAL_LEAD = 0.7  # an arrival is « in place » on the word: it needs this long before it


def candidates(staging: Staging) -> list[Recipe]:
    """The recipes that fit the description, best first (the second choice serves the variety rule).

    An object shown large has none since #279: the « gesture » plan was removed, such a scene is a still image
    (the empty list), which the user can turn into an AI clip.
    """
    if staging.subject == "object":
        return []
    if staging.subject == "scenery":
        return ["living_set"]
    if staging.subject == "group":
        return ["living_scene", "living_set"]
    if staging.action in ("moves", "arrives"):
        return ["entrance", "presence"]
    return ["presence", "entrance"]


def plan_recipes(scenes: Sequence[Staging | None]) -> list[Recipe | None]:
    """First possible choice for every scene, never more than ``MAX_IN_A_ROW`` times in a row the same recipe.

    When the first choice would come back too often the next one is taken; with no next choice the first is kept.
    A scene without description (a script written before the engine) gets ``None`` and breaks the run; an object
    scene gets ``None`` too (a fixed image, #279).
    """
    chosen: list[Recipe | None] = []
    for staging in scenes:
        if staging is None:
            chosen.append(None)
            continue
        options = candidates(staging)
        if not options:
            chosen.append(None)  # an object scene: no plan type, a fixed image (#279)
            continue
        recent = chosen[-MAX_IN_A_ROW:]
        free = [r for r in options if len(recent) < MAX_IN_A_ROW or recent != [r] * MAX_IN_A_ROW]
        if chosen and chosen[-1] == "living_scene":
            free = [r for r in free if r != "living_scene"]  # never twice in a row (#290)
        chosen.append((free or options)[0])
    return chosen


def reason(staging: Staging, recipe: Recipe) -> str:
    """Why this recipe, in French, for the app (« personnage qui arrive : entrée en scène »)."""
    options = candidates(staging)
    first = options[0] if options else recipe
    if staging.subject == "scenery":
        why = "décor seul"
    elif staging.subject == "group":
        why = "groupe"
    elif staging.action == "moves":
        why = "personnage qui se déplace"
    elif staging.action == "arrives":
        why = "personnage qui arrive"
    else:
        why = "personnage"
    text = f"{why} : {RECIPE_LABELS[recipe].lower()}"
    if recipe != first:
        text += " (deuxième choix : le premier serait revenu plus de deux fois de suite)"
    return text


def trigger_instant(timing: SceneTiming, trigger: str) -> float | None:
    """Seconds, from the start of the scene, at which the trigger word is heard (its first occurrence).

    ``None`` when the voice read no such word (the timings come from the real reading, not from the text).
    """
    index = find_emphasis(timing.words, trigger)
    if index is None:
        return None
    return max(0.0, timing.words[index].start - timing.start)


def timing_problems(index: int, staging: Staging, recipe: Recipe | None, timing: SceneTiming) -> list[str]:
    """Warnings (French) when the trigger word falls too early or too late for the recipe. Never blocking."""
    instant = trigger_instant(timing, staging.trigger)
    if instant is None:
        return [f"scène {index + 1} : mot déclencheur « {staging.trigger} » introuvable dans le texte lu"]
    problems: list[str] = []
    word = f"« {staging.trigger} »"
    if recipe == "entrance" and instant < ARRIVAL_LEAD:
        problems.append(
            f"scène {index + 1} : le mot déclencheur {word} tombe à {instant:.1f} s : "
            f"l'arrivée a besoin d'environ {ARRIVAL_LEAD} s avant le mot"
        )
    return problems
