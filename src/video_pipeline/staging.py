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
    "GESTURE_LEAD",
    "GESTURE_TAIL",
    "MAX_IN_A_ROW",
    "RECIPE_LABELS",
    "Recipe",
    "candidates",
    "plan_recipes",
    "reason",
    "timing_problems",
    "trigger_instant",
]

#: The recipes the engine plays (#180), in the order of the table.
Recipe = Literal["crossing", "crowd", "entrance", "closeup", "gesture", "living_set", "presence"]

#: French labels for the app (identifiers stay in English in the code).
RECIPE_LABELS: dict[str, str] = {
    "crossing": "Traversée",
    "crowd": "Foule en couches",
    "entrance": "Entrée en scène",
    "closeup": "Gros plan vivant",
    "gesture": "Geste sur un objet",
    "living_set": "Décor vivant",
    "presence": "Présence",
}

#: Never more than this many times in a row the same recipe: a video of one subject must not look the same.
MAX_IN_A_ROW = 2

#: Time the recipe needs around the trigger word (seconds), to be refined with the render of #180.
ARRIVAL_LEAD = 0.7  # an arrival is « in place » on the word: it needs this long before it
GESTURE_LEAD = 1.4  # a gesture lets go of the object on the word: the hand comes in before…
GESTURE_TAIL = 1.3  # …and the hand leaves after


def candidates(staging: Staging) -> list[Recipe]:
    """The recipes that fit the description, best first (the second choice serves the variety rule)."""
    if staging.subject == "object":
        return ["gesture"]
    if staging.subject == "scenery":
        return ["living_set"]
    if staging.subject == "group":
        return ["crowd"] if staging.action == "cheers" else ["crowd", "crossing", "entrance"]
    if staging.action == "moves":
        return ["crossing", "entrance"]
    if staging.action == "arrives":
        return ["entrance", "crossing"]
    return ["closeup", "presence"] if staging.framing == "close_up" else ["presence", "closeup"]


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
        chosen.append((free or options)[0])
    return chosen


def reason(staging: Staging, recipe: Recipe) -> str:
    """Why this recipe, in French, for the app (« personnage qui arrive : entrée en scène »)."""
    first = candidates(staging)[0]
    if staging.subject == "object":
        why = "objet dans un geste"
    elif staging.subject == "scenery":
        why = "décor seul"
    elif staging.subject == "group":
        why = "groupe qui acclame" if staging.action == "cheers" else "groupe"
    elif staging.action == "moves":
        why = "personnage qui se déplace"
    elif staging.action == "arrives":
        why = "personnage qui arrive"
    elif staging.framing == "close_up":
        why = "personnage en gros plan"
    else:
        why = "personnage en plan moyen ou large"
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
    if recipe == "gesture":
        if instant < GESTURE_LEAD:
            problems.append(
                f"scène {index + 1} : le mot déclencheur {word} tombe à {instant:.1f} s : "
                f"le geste a besoin d'environ {GESTURE_LEAD} s avant le mot"
            )
        if timing.duration - instant < GESTURE_TAIL:
            problems.append(
                f"scène {index + 1} : le mot déclencheur {word} tombe trop tard ({instant:.1f} s sur "
                f"{timing.duration:.1f} s) : le geste a besoin d'environ {GESTURE_TAIL} s après le mot"
            )
    return problems
