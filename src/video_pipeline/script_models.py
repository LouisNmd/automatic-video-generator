"""Schema of ``script.json`` and the checks applied to it.

The video is a hand-drawn 2D cartoon (cel animation). Claude writes, next to
the voice-over, everything the image models need: a small cast whose look is
fixed once (each character gets one reference image, reused in every shot so
faces do not change), the era and place, and one shot per scene. The full
image and animation prompts are built from these fields by
``visuals.prompts``, so the drawing style stays identical in every shot.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import BaseModel, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from .config import Settings, with_duration

#: Story beats, in order. Every scene belongs to one; the video goes through them in this order.
Beat = Literal["hook", "context", "stakes", "turn", "payoff"]
BEATS: tuple[Beat, ...] = ("hook", "context", "stakes", "turn", "payoff")

#: Camera moves the animation model is asked for. Held shots and slow moves look premium in this style.
Camera = Literal["static", "slow_push_in", "slow_pull_out", "slow_pan", "crash_zoom"]

#: Gemini keeps up to 4 characters consistent from reference images.
MAX_CAST = 4

#: What the 2D engine (#178) needs to know about a scene, in closed lists: Claude *describes*, a fixed table
#: (``staging.py``) deduces the recipe. Identifiers stay in English in the code, the app shows French labels.
Subject = Literal["character", "group", "object", "scenery"]
Action = Literal["moves", "arrives", "reacts", "manipulates", "cheers", "none"]
Framing = Literal["close_up", "medium", "wide"]
#: Rain has no value here: the engine reads it in the words of ``decor`` (#316), as it does for snow.
Ambience = Literal["none", "snow", "dust", "smoke"]
CastSize = Literal["adult", "child", "animal"]

_YEAR = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")


class Character(BaseModel):
    """A member of the cast, drawn once as a reference and reused in every shot."""

    id: str = Field(description="Identifiant court en minuscules, sans espace ni accent (ex : 'edward', 'pilote').")
    name: str = Field(description="Nom tel que la voix le dit (ex : 'Edward VIII', 'le pilote').")
    real_person: bool = Field(description="true si c'est une personne historique réelle.")
    size: CastSize = Field(
        default="adult",
        description="adult, child (enfant : dessiné plus petit) ou animal. Sert à la mise en place des plans.",
    )
    look: str = Field(
        description=(
            "En anglais : âge, silhouette, visage, coiffure, vêtements d'époque et UN détail signature "
            "(ex : 'a red scarf', 'a bandaged left arm'). Pour une personne réelle : une version cartoon stylisée, "
            "reconnaissable à son costume, sa coiffure et ses attributs, jamais un portrait réaliste."
        )
    )


class Shot(BaseModel):
    """What the viewer sees during one scene: the first frame, then what happens while the scene lasts.

    The key frame is drawn from ``frame`` alone; the clip animates ``motion`` from that frame. Scripts
    written before the split have one ``action`` (a still): it is read as ``frame``, with no motion.
    """

    frame: str = Field(
        description=(
            "En anglais : l'image de départ, comme une photo. Cadrage (extreme close-up, close-up, medium shot, "
            "wide shot), qui est dans le plan, sa pose et son expression, le décor et les accessoires dont l'action "
            "a besoin. Ex : 'Close-up: she holds a toothpaste tube above her open mouth, eyes half closed'. "
            "Aucun texte lisible à l'image."
        )
    )
    motion: str = Field(
        description=(
            "En anglais : ce qui se passe pendant la scène, dans l'ordre, jusqu'à une pose finale. Une action "
            "principale. Aucune parole."
        )
    )
    characters: list[str] = Field(description="Identifiants (`cast[].id`) des personnages visibles. Liste vide sinon.")
    camera: Camera = Field(
        description=(
            "static : plan fixe ; slow_push_in : lente avancée ; slow_pull_out : lent recul ; slow_pan : lent "
            "panoramique ; crash_zoom : zoom brusque, réservé aux révélations."
        )
    )
    light: str = Field(description="En anglais, la lumière en quelques mots (ex : 'low sunset rim light').")
    #: Single-still format of scripts written before the split (``frame`` is read from it). Never written back.
    action: Annotated[str | None, SkipJsonSchema()] = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_action(cls, data: Any) -> Any:
        """Reads a script of the previous format: its ``action`` becomes the first frame, with no motion."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "frame" not in data and "action" in data:
            data["frame"] = data["action"]
        data.setdefault("motion", "")
        return data


class Staging(BaseModel):
    """How a scene is told to the 2D engine: closed lists and short words, never a style or a recipe.

    The recipe (« plan type ») is *deduced* from ``subject``, ``action`` and ``framing`` by ``staging.candidates``;
    it is never written in the script (a hand-made choice is a per-scene setting of the app).
    """

    subject: Subject = Field(
        description=(
            "Ce qu'on regarde : character (un personnage), group (un groupe, une foule), object (un objet, "
            "montré en gros), scenery (le décor seul, sans personnage)."
        )
    )
    action: Action = Field(
        description=(
            "Ce qui se passe : moves (se déplace), arrives (arrive dans le plan), reacts (réagit, ne bouge pas "
            "d'un lieu à l'autre), manipulates (manipule un objet), cheers (acclame), none (rien : décor, présence)."
        )
    )
    framing: Framing = Field(description="Taille à l'image : close_up (gros plan), medium (moyen), wide (large).")
    trigger: str = Field(
        description=(
            "UN mot de `text` (recopié exactement) sur lequel l'action se produit : l'arrivant est en place sur le "
            "mot, la foule explose sur le mot. Si le mot revient dans la phrase, "
            "c'est sa première occurrence qui compte. Différent de `emphasis` (le mot mis en valeur à l'écran), "
            "mais ils peuvent être égaux."
        )
    )
    decor: str = Field(
        description=(
            "En anglais : le lieu, sans aucun personnage ni objet manipulé (ex : 'a snowy village street at "
            "night, lit windows, a wooden fence')."
        )
    )
    decor_id: str = Field(
        description=(
            "Identifiant court du décor (minuscules, chiffres, - ou _). Un même lieu garde le même identifiant "
            "dans toutes les scènes où il revient : le dessin n'est fait qu'une fois."
        )
    )
    object: str = Field(
        default="",
        description="En anglais : l'objet montré ou manipulé (ex : 'a sealed envelope'). Vide s'il n'y en a pas.",
    )
    #: Where an object ends up: ignored since the « gesture » plan was removed (#279). Still read in old scripts,
    #: no longer asked of Claude (hidden from its schema, like ``image_prompt``).
    target: Annotated[str, SkipJsonSchema()] = ""
    #: Set by the generation on the object scenes of a new script (#310): their default is the « Objet éclairé »
    #: plan. A script written before keeps its still images: nothing is drawn (and paid) again.
    lit_default: Annotated[bool | None, SkipJsonSchema()] = None
    ambience: Ambience = Field(
        default="none",
        description="Effet du décor vivant : none, snow (neige), dust (poussière), smoke (fumée). "
        "Pour la pluie, écrire rain, drizzle ou storm dans decor.",
    )


class Scene(BaseModel):
    text: str = Field(description="Texte lu par la voix-off pour cette scène, en français oral.")
    beat: Beat = Field(
        description=(
            "Temps du récit : hook (image la plus étrange), context (où, quand, qui), stakes (ce qui tourne mal, "
            "puis pire), turn (la décision ou le rebondissement), payoff (la chute qui répond au hook)."
        )
    )
    shot: Shot = Field(description="Le plan dessiné montré pendant cette scène.")
    claims: list[str] = Field(
        description=(
            "Affirmations factuelles vérifiables faites dans cette scène (dates, noms, chiffres, événements), "
            "une par élément, reformulées de façon autonome. Liste vide si la scène n'affirme aucun fait."
        )
    )
    #: What the 2D engine needs (#178). Optional: scripts written before it load without it and keep their path.
    staging: Staging | None = Field(
        default=None,
        description=(
            "Description de la scène pour le moteur d'animation 2D, avec des mots d'une liste fermée. Obligatoire."
        ),
    )
    #: Prompt of the key frame written by the user in the app; replaces the one built from the shot.
    #: Hidden from the schema given to Claude: a script is never generated with it.
    image_prompt: Annotated[str | None, SkipJsonSchema()] = None
    #: Prompt of the clip written by the user; replaces the one built from the shot (silence rule kept).
    motion_prompt: Annotated[str | None, SkipJsonSchema()] = None
    #: Key word of the scene (a word or a group of 3 at most, as written in ``text``): coloured in the captions and
    #: underlined by a brief zoom and a sound. Written by Claude (null for about one scene in three) or by hand.
    emphasis: str | None = Field(
        default=None,
        description=(
            "Un mot (ou un groupe de 3 mots au plus) de `text`, le plus fort de la scène : un chiffre, un nom "
            "propre, un mot de relance, un mot d'émotion. Recopié exactement comme dans `text`. "
            "null pour environ une scène sur trois."
        ),
    )


class Essential(BaseModel):
    """One thing the viewer must have understood by the end, and the scenes whose voice says it."""

    fact: str = Field(
        description="Une information que le spectateur doit avoir comprise, en une phrase simple (français)."
    )
    scenes: list[int] = Field(description="Numéros (à partir de 0) des scènes dont la voix dit cette information.")


#: How many essentials a script written by Claude must plan.
ESSENTIALS_COUNT = (4, 7)


class DurationFit(BaseModel):
    """Claude's honest judgement: does this subject fit in the duration asked? (written before the script)."""

    needed_seconds: tuple[int, int] = Field(
        description=(
            "Durée qu'il faut pour raconter CLAIREMENT cette histoire, toutes les informations indispensables dites."
        )
    )
    verdict: Literal["ok", "too_long", "too_short"] = Field(description="Ce sujet par rapport à la durée demandée.")
    reason: str = Field(description="En une phrase, en français : pourquoi.")


#: A script this far (fraction) outside the duration asked is flagged strongly in the app.
DURATION_TOLERANCE = 0.15


#: The emotion a video aims at (#114): high-arousal positive or surprising ones are shared more than sadness
#: (Berger & Milkman 2012, news articles then experiments: to confirm on our own videos).
Emotion = Literal["awe", "surprise", "tension"]
EMOTIONS: tuple[str, ...] = ("awe", "surprise", "tension")
EMOTION_LABELS: dict[str, str] = {"awe": "Émerveillement", "surprise": "Surprise", "tension": "Tension"}


class Script(BaseModel):
    # First on purpose: the model judges the subject before it writes anything (and before ``essentials``).
    fit: DurationFit | None = Field(
        default=None,
        description=(
            "Jugement honnête : ce sujet tient-il dans la durée demandée ? Si le sujet est trop riche, écris quand "
            "même le meilleur script DANS la durée demandée, avec un seul fil, et dis-le ici."
        ),
    )
    # Chosen before anything is written: the hook, the turn and the payoff aim at it. Absent in older scripts.
    emotion: Emotion | None = Field(
        default=None,
        description=(
            "L'émotion que la vidéo vise, choisie AVANT d'écrire : awe (émerveillement), surprise ou tension. "
            "La chute la provoque. Jamais de colère fabriquée ni d'indignation, et pas seulement de la tristesse."
        ),
    )
    title: str = Field(description="Titre court et émotionnel, terminé par un seul emoji (ex : 'Il a tout quitté 😨').")
    hook: str = Field(description="Phrase d'accroche très courte, reprise au début de la première scène.")
    setting: str = Field(
        description="En anglais : époque et lieu de l'histoire (ex : 'England, 1936, royal palaces, London streets')."
    )
    palette: Literal["warm", "cold"] = Field(
        description=(
            "warm : palette chaude et poussiéreuse (pêche, ocre, orange brûlé) ; cold : palette froide avec une "
            "seule source de lumière chaude (neige, nuit, mer)."
        )
    )
    cast: list[Character] = Field(description=f"Les personnages récurrents, de 1 à {MAX_CAST}, le principal d'abord.")
    # Before ``scenes`` on purpose: the order of the fields guides the model, which plans before it writes.
    essentials: list[Essential] = Field(
        default_factory=list,
        description=(
            "4 à 7 informations indispensables pour comprendre l'histoire (qui, où/quand, l'enjeu, le retournement, "
            "l'issue, pourquoi c'est surprenant), écrites AVANT les scènes."
        ),
    )
    scenes: list[Scene] = Field(description="Scènes dans l'ordre de lecture.")
    description: str = Field(description="Légende de publication (1 à 2 phrases, sans hashtags).")
    hashtags: list[str] = Field(description="3 à 6 hashtags pertinents, sans le caractère #.")


_AUDIO_TAG = re.compile(r"\s*\[[^\]]*\]")


def spoken_words(text: str) -> list[str]:
    """The words the voice reads: audio tags such as ``[sighs]`` are directions, not words."""
    return _AUDIO_TAG.sub("", text).split()


def word_count(script: Script) -> int:
    return sum(len(spoken_words(scene.text)) for scene in script.scenes)


def estimated_duration(script: Script, settings: Settings) -> float:
    """Spoken duration estimated from the number of words."""
    return word_count(script) / settings.project.words_per_second


def ends_with_emoji(text: str) -> bool:
    """True when the last visible character of ``text`` is an emoji (symbol, other)."""
    stripped = text.rstrip().rstrip("️‍")
    return bool(stripped) and unicodedata.category(stripped[-1]) == "So"


def first_sentence(text: str) -> str:
    return re.split(r"[.!?…]", text.strip(), maxsplit=1)[0]


#: A dot that does not end a sentence: inside a number (« 1.500 ») or after these abbreviations. Other
#: abbreviations (« etc. », initials) are not recognised.
_NOT_AN_END = r"(?<=\d)\.(?=\d)|(?<=\bM)\.|(?<=\bMme)\.|(?<=\bSt)\."
_SENTENCE_END = re.compile(rf"(?:(?!{_NOT_AN_END})[.!?…])+(?:\s*»)?")


class HookParts(NamedTuple):
    #: The first sentence, closing mark included: what is shown as the hook.
    sentence: str
    #: The closing mark alone (empty when the text has none).
    mark: str
    #: What follows in the same scene.
    rest: str


def hook_sentence(text: str) -> HookParts:
    """The first sentence of ``text`` with its mark, and the rest, for display (#312).

    :func:`first_sentence` keeps its own contract: the word rules are counted with it.
    """
    text = text.strip()
    end = _SENTENCE_END.search(text)
    if end is None:
        return HookParts(text, "", "")
    return HookParts(text[: end.end()], end.group().strip(" »"), text[end.end() :].strip())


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

    if not ends_with_emoji(script.title):
        problems.append("le titre doit se terminer par un emoji")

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
        from .rhythm import pacing_problems, rhythm_problems  # lazy: effects → motion_writer → this module

        problems += essentials_problems(script)
        if script.emotion is None:
            problems.append("emotion absente : choisis awe, surprise ou tension avant d'écrire le script")
        problems += rhythm_problems(script)
        problems += pacing_problems(script, project.pacing)

    if script.scenes:
        hook = first_sentence(script.scenes[0].text)
        hook_words = len(spoken_words(hook))
        if hook_words > project.max_hook_words:
            problems.append(f"le hook (première phrase) fait {hook_words} mots, maximum {project.max_hook_words}")
        if _YEAR.search(hook):
            problems.append("le hook ne doit pas commencer par une date : ouvre sur l'image la plus étrange")
    return problems


def staging_problems(index: int, scene: Scene) -> list[str]:
    """The description of the scene for the 2D engine: complete, and consistent (for a script written by Claude)."""
    from .effects import trigger_problem  # lazy: effects → motion_writer → this module

    staging = scene.staging
    if staging is None:
        return [f"scène {index} : staging absent (sujet, action, cadrage, mot déclencheur, décor)"]
    problems: list[str] = []
    problem = trigger_problem(scene.text, staging.trigger)
    if problem:
        problems.append(f"scène {index} : staging.trigger : {problem}")
    if not staging.decor.strip():
        problems.append(f"scène {index} : staging.decor vide (le lieu, sans personnage)")
    if not re.fullmatch(r"[a-z0-9_-]+", staging.decor_id):
        problems.append(
            f"scène {index} : staging.decor_id « {staging.decor_id} » invalide (minuscules, chiffres, - ou _)"
        )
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
