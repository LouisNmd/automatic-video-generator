"""Schema of ``script.json`` and the checks applied to it."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from .config import Settings


class Scene(BaseModel):
    text: str = Field(description="Texte lu par la voix-off pour cette scène, en français oral.")
    visual_query: str = Field(
        description=(
            "Requête pour une banque d'images (Pixabay), en anglais, concrète et visuelle (ex : 'medieval king crown')."
        )
    )
    archive_query: str = Field(
        description=(
            "Requête pour une image d'archive libre de droits (Wikimedia Commons) quand la scène montre une "
            "personne, un lieu, un objet ou un document réel et précis (ex : 'Edward VIII 1936', "
            "'Instrument of Abdication 1936'). Chaîne vide si une image d'illustration suffit."
        )
    )
    claims: list[str] = Field(
        description=(
            "Affirmations factuelles vérifiables faites dans cette scène (dates, noms, chiffres, événements), "
            "une par élément, reformulées de façon autonome. Liste vide si la scène n'affirme aucun fait."
        )
    )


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
        if not scene.visual_query.strip():
            problems.append(f"scène {i} : visual_query vide")
    if script.scenes:
        hook = re.split(r"[.!?…]", script.scenes[0].text.strip(), maxsplit=1)[0]
        if len(hook.split()) > project.max_hook_words:
            problems.append(
                f"le hook (première phrase) fait {len(hook.split())} mots, maximum {project.max_hook_words}"
            )
    return problems
