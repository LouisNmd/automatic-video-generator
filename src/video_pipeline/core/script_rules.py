"""The rules a script must meet: what is refused, in French, for the model or the person to fix."""

from __future__ import annotations

import re
from typing import Literal

from .config import Settings, with_duration
from .rhythm import rhythm_problems
from .script_models import (
    MAX_CAST,
    Beat,
    Scene,
    Script,
    estimated_duration,
    first_sentence,
    hook_word_count,
    spoken_words,
    word_count,
)
from .script_plan import plan_problems

BEATS: tuple[Beat, ...] = ("hook", "context", "stakes", "turn", "payoff")


_YEAR = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")


#: How many essentials a script written by Claude must plan.
ESSENTIALS_COUNT = (4, 7)


#: A script this far (fraction) outside the duration asked is flagged strongly in the app.
DURATION_TOLERANCE = 0.15


def duration_offset(script: Script, settings: Settings) -> Literal["too_long", "too_short"] | None:
    """``too_long`` / ``too_short`` when the script is more than 15 % outside the duration aimed at."""
    low, high = settings.project.target_duration_seconds
    duration = estimated_duration(script, settings)
    if duration > high * (1 + DURATION_TOLERANCE):
        return "too_long"
    if duration < low * (1 - DURATION_TOLERANCE):
        return "too_short"
    return None


def validate_script(
    script: Script,
    settings: Settings,
    *,
    require_motion: bool = False,
    duration: tuple[int, int] | None = None,
) -> list[str]:
    """Return the list of problems (in French), empty when the script is fine.

    ``duration``: the duration of the video when it has its own (else the settings' one).

    ``require_motion`` is set for a script just written by Claude: scripts of the previous format have no
    motion, and the editor must keep accepting them.
    """
    problems: list[str] = []
    settings = with_duration(settings, duration)  # a video with its own duration: its scene count follows
    project = settings.project
    low, high = project.target_duration_seconds
    min_scenes, max_scenes = project.scene_count

    if not min_scenes <= len(script.scenes) <= max_scenes:
        problems.append(f"{len(script.scenes)} scènes au lieu de {min_scenes} à {max_scenes}")

    spoken = estimated_duration(script, settings)
    if not low <= spoken <= high:
        target_words = (round(low * project.words_per_second), round(high * project.words_per_second))
        problems.append(
            f"{word_count(script)} mots au total, soit ~{spoken:.0f}s de voix-off ; "
            f"il en faut entre {target_words[0]} et {target_words[1]} pour {low}-{high}s"
        )

    problems += _cast_problems(script)

    for i, scene in enumerate(script.scenes):
        words = len(spoken_words(scene.text))
        if not scene.text.strip():
            problems.append(f"scène {i} : texte vide")
        elif words > project.max_scene_words:
            problems.append(
                f"scène {i} : {words} mots, maximum {project.max_scene_words} (coupe-la en deux scènes plus courtes)"
            )
        if not scene.shot.frame.strip():
            problems.append(f"scène {i} : shot.frame vide")
        if require_motion:
            problems += motion_problems(i, scene, script)
            problems += staging_problems(i, scene)
        unknown = [c for c in scene.shot.characters if c not in {member.id for member in script.cast}]
        if unknown:
            problems.append(f"scène {i} : personnages absents de cast : {', '.join(unknown)}")

    problems += _beat_problems(script)
    if require_motion:
        problems += essentials_problems(script)
        problems += plan_problems(script.plan, [scene.beat for scene in script.scenes])
        if script.emotion is None:
            problems.append("emotion absente : choisis awe, surprise ou tension avant d'écrire le script")
        problems += rhythm_problems(script, project.max_key_words)

    if script.scenes:
        hook = first_sentence(script.scenes[0].text)
        hook_words = hook_word_count(hook)
        if hook_words > project.max_hook_words:
            problems.append(f"le hook (première phrase) fait {hook_words} mots, maximum {project.max_hook_words}")
        if _YEAR.search(hook):
            problems.append("le hook ne doit pas commencer par une date : ouvre sur l'image la plus étrange")
    return problems


def staging_problems(index: int, scene: Scene) -> list[str]:
    """The description of the scene for the 2D engine: complete, and consistent (for a script written by Claude)."""
    staging = scene.staging
    if staging is None:
        return [f"scène {index} : staging absent (sujet, action, cadrage, décor)"]
    problems: list[str] = []
    if not staging.decor.strip():
        problems.append(f"scène {index} : staging.decor vide (le lieu de la scène)")
    wants_object = staging.subject == "object" or staging.action == "manipulates"
    if wants_object and not staging.object.strip():
        problems.append(f"scène {index} : staging.object vide alors que la scène montre ou manipule un objet")
    if staging.subject == "scenery" and scene.shot.characters:
        problems.append(f"scène {index} : staging.subject « scenery » mais shot.characters n'est pas vide")
    return problems


def essentials_problems(script: Script) -> list[str]:
    """The plan of the story: 4 to 7 pieces of information, each said by at least one existing scene."""
    problems: list[str] = []
    low, high = ESSENTIALS_COUNT
    if not low <= len(script.essentials) <= high:
        problems.append(f"{len(script.essentials)} informations dans essentials au lieu de {low} à {high}")
    for n, essential in enumerate(script.essentials, start=1):
        if not essential.scenes:
            problems.append(f"essentials : l'information {n} n'est dite par aucune scène (scenes vide)")
            continue
        unknown = [i for i in essential.scenes if not 0 <= i < len(script.scenes)]
        if unknown:
            problems.append(
                f"essentials : l'information {n} renvoie à des scènes inexistantes : {', '.join(map(str, unknown))}"
            )
    return problems


MOTION_WORDS = (8, 40)


def motion_problems(index: int, scene: Scene, script: Script) -> list[str]:
    """What happens in the scene: one main action, short enough for a 3-5 second clip."""
    problems: list[str] = []
    motion = scene.shot.motion.strip()
    if not motion:
        return [f"scène {index} : shot.motion vide (ce qui se passe pendant la scène)"]
    words = len(motion.split())
    low, high = MOTION_WORDS
    if not low <= words <= high:
        problems.append(f"scène {index} : shot.motion fait {words} mots, il en faut de {low} à {high}")
    on_screen = set(scene.shot.characters)
    for member in script.cast:
        if member.id not in on_screen and re.search(rf"\b{re.escape(member.id)}\b", motion.lower()):
            problems.append(
                f"scène {index} : « {member.id} » est cité dans shot.motion mais n'est pas dans shot.characters"
            )
    return problems


def _cast_problems(script: Script) -> list[str]:
    problems: list[str] = []
    if not 1 <= len(script.cast) <= MAX_CAST:
        problems.append(f"{len(script.cast)} personnages dans cast, il en faut de 1 à {MAX_CAST}")
    ids = [member.id for member in script.cast]
    for duplicate in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"cast : identifiant « {duplicate} » en double")
    for member in script.cast:
        if not re.fullmatch(r"[a-z0-9_-]+", member.id):
            problems.append(f"cast : identifiant « {member.id} » invalide (minuscules, chiffres, - ou _)")
        if not member.look.strip():
            problems.append(f"cast : « {member.id} » n'a pas de look")
    return problems


def _beat_problems(script: Script) -> list[str]:
    if not script.scenes:
        return []
    problems: list[str] = []
    beats = [scene.beat for scene in script.scenes]
    if beats[0] != "hook":
        problems.append("la première scène doit être le hook (beat « hook »)")
    if beats[-1] != "payoff":
        problems.append("la dernière scène doit être la chute (beat « payoff »)")
    order = [BEATS.index(beat) for beat in beats]
    for i in range(1, len(order)):
        if order[i] < order[i - 1]:
            problems.append(f"scène {i} : le beat « {beats[i]} » revient en arrière après « {beats[i - 1]} »")
            break
    missing = [beat for beat in BEATS if beat not in beats]
    if missing:
        problems.append(f"temps du récit absents : {', '.join(missing)}")
    return problems
