"""Schema of ``script.json`` and the checks applied to it."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, model_validator

from .config import Settings


class VisualPlan(BaseModel):
    """What the image of a scene must show, and where to look for it."""

    description: str = Field(
        description=(
            "En anglais : l'image idéale pour ce que dit la voix à ce moment, concrète et précise "
            "(qui ou quoi, type de document, époque). Ex : 'Black and white press photo of King Edward VIII "
            "speaking into a BBC microphone, 1936'."
        )
    )
    entities: list[str] = Field(
        description=(
            "Titres exacts des articles Wikipédia anglais des personnes, lieux, événements, objets ou documents "
            "montrés (ex : 'Edward VIII', 'Wallis Simpson', 'Instrument of Abdication'). Liste vide si aucun."
        )
    )
    queries: list[str] = Field(
        description=(
            "1 à 3 requêtes en anglais pour des fonds d'archives (Wikimedia Commons, Library of Congress, "
            "Europeana, musées), de la plus précise à la plus large (ex : 'Edward VIII abdication broadcast 1936', "
            "'Edward VIII 1936')."
        )
    )
    era: str = Field(description="Époque montrée : année ou période ('1936', '1930s', 'XVIIIe siècle'). Vide sinon.")


def visual_plan(scene: dict[str, Any]) -> VisualPlan:
    """Visual plan of a scene of ``script.json``, also for scripts written before ``visual`` existed."""
    raw = scene.get("visual")
    if isinstance(raw, dict):
        return VisualPlan.model_validate({"description": "", "entities": [], "queries": [], "era": "", **raw})
    # Older scripts: archive_query (precise archive image) and visual_query (illustration).
    archive = str(scene.get("archive_query") or "").strip()
    visual = str(scene.get("visual_query") or "").strip()
    return VisualPlan(
        description=visual or archive or str(scene.get("text", "")),
        entities=[],
        queries=[q for q in (archive, visual) if q],
        era="",
    )


class Scene(BaseModel):
    text: str = Field(description="Texte lu par la voix-off pour cette scène, en français oral.")
    visual: VisualPlan = Field(description="Image à montrer pendant cette scène.")
    claims: list[str] = Field(
        description=(
            "Affirmations factuelles vérifiables faites dans cette scène (dates, noms, chiffres, événements), "
            "une par élément, reformulées de façon autonome. Liste vide si la scène n'affirme aucun fait."
        )
    )

    @model_validator(mode="before")
    @classmethod
    def _upgrade_old_fields(cls, data: Any) -> Any:
        if isinstance(data, dict) and "visual" not in data:
            data = {**data, "visual": visual_plan(data).model_dump()}
        return data


class Script(BaseModel):
    title: str = Field(description="Titre accrocheur de la vidéo.")
    hook: str = Field(description="Phrase d'accroche très courte, reprise au début de la première scène.")
    scenes: list[Scene] = Field(description="Scènes dans l'ordre de lecture.")
    description: str = Field(description="Légende de publication (1 à 2 phrases, sans hashtags).")
    hashtags: list[str] = Field(description="3 à 6 hashtags pertinents, sans le caractère #.")


def word_count(script: Script) -> int:
    return sum(len(scene.text.split()) for scene in script.scenes)


def estimated_duration(script: Script, settings: Settings) -> float:
    """Spoken duration estimated from the number of words."""
    return word_count(script) / settings.project.words_per_second


def validate_script(script: Script, settings: Settings) -> list[str]:
    """Return the list of problems (in French), empty when the script is fine."""
    problems: list[str] = []
    low, high = settings.project.target_duration_seconds
    min_scenes, max_scenes = settings.project.scene_count

    if not min_scenes <= len(script.scenes) <= max_scenes:
        problems.append(f"{len(script.scenes)} scènes au lieu de {min_scenes} à {max_scenes}")

    duration = estimated_duration(script, settings)
    if not low <= duration <= high:
        target_words = (round(low * settings.project.words_per_second), round(high * settings.project.words_per_second))
        problems.append(
            f"{word_count(script)} mots au total, soit ~{duration:.0f}s de voix-off ; "
            f"il en faut entre {target_words[0]} et {target_words[1]} pour {low}-{high}s"
        )

    project = settings.project
    for i, scene in enumerate(script.scenes):
        words = len(scene.text.split())
        if not scene.text.strip():
            problems.append(f"scène {i} : texte vide")
        elif words > project.max_scene_words:
            problems.append(
                f"scène {i} : {words} mots, maximum {project.max_scene_words} (coupe-la en deux scènes plus courtes)"
            )
        if not scene.visual.description.strip():
            problems.append(f"scène {i} : visual.description vide")
        if not scene.visual.entities and not scene.visual.queries:
            problems.append(f"scène {i} : ni entities ni queries pour trouver une image d'archive")
    if script.scenes:
        hook = re.split(r"[.!?…]", script.scenes[0].text.strip(), maxsplit=1)[0]
        if len(hook.split()) > project.max_hook_words:
            problems.append(
                f"le hook (première phrase) fait {len(hook.split())} mots, maximum {project.max_hook_words}"
            )
    return problems
