"""The checks of the « schéma animé » plan: what leaves the closed lists or contradicts the text is refused.

Each message is in French and says what to change: it is sent back to Claude and shown to the person. ``usable``
turns any plan into one that can always be drawn: a schema never blocks an edit.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from .diagram_plan import FIGURES, LARGE, MAX_CHARS, MAX_WORDS, DiagramPlan, SceneEntry, Sheet, Sightings
from .numbers_fr import Atom, Parser
from .timeline import SceneTiming, Timeline

#: A scene of ``script.json``; only its ``text`` is read.
ScriptScene = Mapping[str, Any]

#: Round figures that stand for their number (« une trentaine » says 30).
APPROXIMATIONS = {
    "douzaine": 12,
    "quinzaine": 15,
    "vingtaine": 20,
    "trentaine": 30,
    "quarantaine": 40,
    "cinquantaine": 50,
    "soixantaine": 60,
    "centaine": 100,
}
#: How each required field is named in « il manque … ».
FIELD_NAMES = {
    "text": "le texte",
    "focus": "l'objet à montrer",
    "belief": "l'identifiant de l'idée",
    "title": "le titre",
    "verdict": "le verdict (VRAI, FAUX ou TRAHI)",
    "kind": "le genre de l'action",
    "left": "le côté gauche",
    "right": "le côté droit",
    "pairs": "la paire à comparer (1 ou 2)",
    "points": "les deux points de la frise",
    "value": "le nombre",
    "unit": "l'unité",
    "bars": "les barres (2 ou 3)",
    "direction": "le sens (séparer ou rassembler)",
    "source": "le nom du tout",
    "items": "les parties (2 à 6)",
}
_COUNTS = {"pairs": (1, 2), "points": (2, 2), "bars": (2, 3), "items": (2, 6)}
_GROUPED = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)|\d+")
_WORDS = re.compile(r"[^\W\d_]+")


def _fold(text: str) -> str:
    """Lower case, no accents, straight apostrophes."""
    decomposed = unicodedata.normalize("NFD", text.casefold().replace("’", "'"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def spoken_at(scene: SceneTiming, word: str) -> float | None:
    """When ``word`` is first said in the scene: itself, after an elision, or the start of a longer word."""
    wanted = _fold(word).strip(' ,.;:!?«»"()…')
    if not wanted:
        return None
    for spoken in scene.words:
        said = _fold(spoken.text).strip(' ,.;:!?«»"()…')
        if said.startswith(wanted) or said.endswith("'" + wanted):
            return spoken.start
    return None


def numbers_in(text: str) -> set[int]:
    """The whole numbers a text says, written in digits or in words."""
    found = {int(re.sub(r"\D", "", digits)) for digits in _GROUPED.findall(text)}
    words = _WORDS.findall(text.casefold())
    found |= {APPROXIMATIONS[w.rstrip("s")] for w in words if w.rstrip("s") in APPROXIMATIONS}
    parser = Parser([Atom(word, i) for i, word in enumerate(words)])
    i = 0
    while i < len(words):
        number = parser.number(i)
        if number:
            found.add(number[0])
            i = number[1]
        else:
            i += 1
    return found


def _shown_texts(sheet: Sheet) -> list[str]:
    """Every text the figure writes on screen."""
    texts = [sheet.text, sheet.title, sheet.unit, sheet.before, sheet.source, sheet.between, *sheet.items]
    texts += [side for pair in sheet.pairs for side in (pair.left, pair.right)]
    texts += [part for point in sheet.points for part in (point.mark, point.caption)]
    texts += [part for bar in sheet.bars for part in (bar.name, bar.shown)]
    texts += [node.name for node in (sheet.left, sheet.right) if node.kind == "text"]
    return [text for text in texts if text]


def _missing(sheet: Sheet) -> list[str]:
    problems = []
    for name in FIGURES[sheet.figure].required:
        value = getattr(sheet, name)
        if name in ("left", "right"):
            empty = value.kind == "none" or not value.name.strip()
        elif name in _COUNTS:
            low, high = _COUNTS[name]
            empty = not low <= len(value) <= high
        else:
            empty = not (value.strip() if isinstance(value, str) else value)
        if empty:
            problems.append(f"il manque {FIELD_NAMES[name]}")
    return problems


def _number_problems(sheet: Sheet, said: set[int]) -> list[str]:
    values = [n for text in _shown_texts(sheet) for n in numbers_in(text) if not _is_reference(sheet, text, n)]
    if sheet.figure == "number" and sheet.value:
        values.append(sheet.value)
    return [f"le nombre {n} n'est pas dit" for n in dict.fromkeys(values) if n not in said]


def _is_reference(sheet: Sheet, text: str, number: int) -> bool:
    """The « 1 » a comparison measures against is not a fact."""
    return number == 1 and any(bar.shown == text for bar in sheet.bars)


def _object_problems(sheet: Sheet, index: int, sightings: Sightings, cast_ids: Collection[str]) -> list[str]:
    seen = sightings.scene(index)
    wanted = [sheet.focus] if sheet.focus else []
    wanted += [node.name for node in (sheet.left, sheet.right) if node.kind == "object"]
    problems = [f"objet « {name} » introuvable dans l'image" for name in wanted if not seen.find(name)]
    problems += [
        f"personnage « {node.name} » inconnu"
        for node in (sheet.left, sheet.right)
        if node.kind == "character" and node.name not in cast_ids
    ]
    return problems


def _belief_problems(plan: DiagramPlan, index: int) -> list[str]:
    sheet = plan.sheet(index)
    indexes = sorted(int(key) for key in plan.scenes if key.isdigit())
    if sheet.figure == "belief" and sheet.belief:
        if any(plan.sheet(i).figure == "belief" and plan.sheet(i).belief == sheet.belief for i in indexes if i < index):
            return ["identifiant d'idée déjà pris"]
        verdicts = (plan.sheet(i) for i in indexes if i > index)
        if not any(other.figure == "verdict" and other.belief == sheet.belief for other in verdicts):
            return ["cette idée n'est jamais tranchée : ajoutez un Verdict plus loin"]
    if sheet.figure == "verdict" and sheet.belief:
        before = [plan.sheet(i) for i in indexes if i < index]
        opened = any(other.figure == "belief" and other.belief == sheet.belief for other in before)
        closed = any(other.figure == "verdict" and other.belief == sheet.belief for other in before)
        if not opened or closed:
            return ["ce verdict n'a pas d'idée à trancher avant lui"]
    return []


def sheet_problems(
    plan: DiagramPlan,
    index: int,
    script_scenes: Sequence[ScriptScene],
    timeline: Timeline,
    sightings: Sightings,
    cast_ids: Collection[str],
) -> list[str]:
    """What is wrong with the sheet of scene ``index``, in French."""
    sheet = plan.sheet(index)
    scene = timeline.scenes[index] if index < len(timeline.scenes) else None
    said_so_far = " ".join(str(s.get("text", "")) for s in script_scenes[: index + 1])
    said_so_far += " " + " ".join(w.text for s in timeline.scenes[: index + 1] for w in s.words)
    problems = _missing(sheet)
    if index == 0 and sheet.figure not in LARGE:
        allowed = ", ".join(spec.label for figure, spec in FIGURES.items() if figure in LARGE)
        problems.append(f"la première scène garde une grande image : {allowed}")
    before = [plan.sheet(i).figure for i in (index - 2, index - 1) if i >= 0]
    if sheet.figure != "picture" and before == [sheet.figure, sheet.figure]:
        problems.append(f"troisième « {FIGURES[sheet.figure].label} » de suite : choisissez un autre schéma")
    if sheet.figure != "picture" and (scene is None or all(spoken_at(scene, word) is None for word in sheet.triggers)):
        problems.append("aucun mot déclencheur trouvé dans la phrase")
    problems += [
        f"« {text} » est trop long : {MAX_WORDS} mots et {MAX_CHARS} caractères au plus"
        for text in [*_shown_texts(sheet), *([str(sheet.value)] if sheet.value else [])]
        if len(text) > MAX_CHARS or len(text.split()) > MAX_WORDS
    ]
    problems += _number_problems(sheet, numbers_in(said_so_far))
    if sheet.date:
        in_scene = str(script_scenes[index].get("text", "")) if index < len(script_scenes) else ""
        in_scene += " " + " ".join(w.text for w in scene.words) if scene else ""
        if not numbers_in(sheet.date) or not numbers_in(sheet.date) <= numbers_in(in_scene):
            problems.append(f"la date {sheet.date} n'est pas dans la scène")
    problems += _object_problems(sheet, index, sightings, cast_ids)
    return problems + _belief_problems(plan, index)


def plan_problems(
    plan: DiagramPlan,
    script_scenes: Sequence[ScriptScene],
    timeline: Timeline,
    sightings: Sightings,
    cast_ids: Collection[str],
) -> dict[int, list[str]]:
    """The scenes with a wrong sheet, with the reasons."""
    found = {
        i: sheet_problems(plan, i, script_scenes, timeline, sightings, cast_ids) for i in range(len(script_scenes))
    }
    return {i: problems for i, problems in found.items() if problems}


def usable(
    plan: DiagramPlan,
    script_scenes: Sequence[ScriptScene],
    timeline: Timeline,
    sightings: Sightings,
    cast_ids: Collection[str],
) -> tuple[DiagramPlan, dict[int, str]]:
    """A plan that can always be drawn, with one sheet per scene, and why each refused scene is a plain picture."""
    scenes: dict[str, SceneEntry] = {}
    reasons: dict[int, str] = {}
    for i, script_scene in enumerate(script_scenes):
        entry = plan.scenes.get(str(i))
        if entry is None:
            reasons[i] = "pas de fiche pour cette scène"
        elif entry.text and entry.text != script_scene.get("text"):
            reasons[i] = "la phrase a changé depuis la fiche"
        else:
            scenes[str(i)] = entry
            continue
        scenes[str(i)] = _plain(entry, str(script_scene.get("text", "")))
    result = plan.model_copy(update={"scenes": scenes})
    # Again after each pass: a belief whose verdict fell is no longer decided. A plain picture is never refused.
    while problems := plan_problems(result, script_scenes, timeline, sightings, cast_ids):
        for i, found in problems.items():
            reasons[i] = found[0]
            scenes[str(i)] = _plain(scenes[str(i)], str(script_scenes[i].get("text", "")))
        result = result.model_copy(update={"scenes": dict(scenes)})
    return result, reasons


def _plain(entry: SceneEntry | None, text: str) -> SceneEntry:
    """The fallback of a scene: its drawing alone, keeping the word on the arrow that leaves it."""
    link = entry.sheet.link if entry else ""
    return SceneEntry(sheet=Sheet(link=link), by=entry.by if entry else "claude", text=text)
