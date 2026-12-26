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
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from .config import Settings
from .delivery import Delivery, known
from .script_plan import ScriptPlan

#: Story beats, in order. Every scene belongs to one; the video goes through them in this order.
Beat = Literal["hook", "context", "stakes", "turn", "payoff"]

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


class Character(BaseModel):
    """A member of the cast, drawn once as a reference and reused in every shot."""

    id: str = Field(description="Identifiant court en minuscules, sans espace ni accent (ex : 'edward', 'pilote').")
    name: str = Field(description="Nom tel que la voix le dit (ex : 'Edward VIII', 'le pilote').")
    real_person: bool = Field(description="true si c'est une personne historique réelle.")
    look: str = Field(
        description=(
            "En anglais : âge, silhouette, visage, coiffure, vêtements d'époque et UN détail signature "
            "(ex : 'a red scarf', 'a bandaged left arm'). Pour une personne réelle : une version cartoon stylisée, "
            "reconnaissable à son costume, sa coiffure et ses attributs, jamais un portrait réaliste."
        )
    )
    #: Shown in the app, kept beside the run and never in script.json (#466).
    look_fr: str = Field("", exclude=True, description="La traduction en français de `look`.")


class Shot(BaseModel):
    """What the viewer sees during one scene: the first frame, then what happens while the scene lasts.

    The key frame is drawn from ``frame`` alone; the clip animates ``motion`` from that frame. Scripts
    written before the split have one ``action`` (a still): it is read as ``frame``, with no motion.
    """

    # ``motion_fr`` is read from Claude and never written: one schema for the app's types, not two.
    model_config = ConfigDict(json_schema_mode_override="validation")

    frame: str = Field(
        description=(
            "En anglais : l'image de départ, un instant saisi en pleine action. "
            "Cadrage (extreme close-up, close-up, medium shot, "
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
    motion_fr: str = Field("", exclude=True, description="La traduction en français de `motion`.")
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
            "d'un lieu à l'autre), manipulates (manipule un objet), cheers (acclame), none (rien : décor, présence). "
            "L'image est fixe : la pose montre le sommet du geste."
        )
    )
    framing: Framing = Field(description="Taille à l'image : close_up (gros plan), medium (moyen), wide (large).")
    decor: str = Field(
        description=(
            "En anglais : le lieu où se passe la scène, pour la situer (ex : 'a snowy village street at night, lit "
            "windows, a wooden fence'). Ce qu'on y voit est dans `shot.frame`. Quand l'histoire revient au même "
            "endroit, décris-le avec les mêmes éléments."
        )
    )
    object: str = Field(
        default="",
        description="En anglais : l'objet montré ou manipulé (ex : 'a sealed envelope'). Vide s'il n'y en a pas.",
    )
    #: Where an object ends up: ignored since the « gesture » plan was removed (#279). Still read in old scripts,
    #: no longer asked of Claude (hidden from its schema, like ``image_prompt``).
    target: Annotated[str, SkipJsonSchema()] = ""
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
    #: Key word of the scene (a word or a group of 3 at most, as written in ``text``): written in its own font in the
    #: captions (#376). A few scenes only have one, written by Claude or by hand.
    #: How the voice says the scene (#499); None = neutral. Never part of ``text``.
    delivery: Delivery | None = Field(
        default=None,
        description=(
            "Intonation de la voix pour cette scène : intrigued, astonished, tense, somber ou awed. null = neutre, "
            "le cas de la plupart des scènes."
        ),
    )

    @field_validator("delivery", mode="before")
    @classmethod
    def _unknown_is_neutral(cls, value: object) -> str | None:
        return known(value)

    emphasis: str | None = Field(
        default=None,
        description=(
            "Un mot (ou un groupe de 3 mots au plus) de `text`, recopié exactement, seulement sur un des rares moments "
            "les plus forts de la vidéo (chiffre qui surprend, retournement, chute). null partout ailleurs."
        ),
    )


class Essential(BaseModel):
    """One thing the viewer must have understood by the end, and the scenes whose voice says it."""

    fact: str = Field(
        description="Une information que le spectateur doit avoir comprise, en une phrase simple (français)."
    )
    scenes: list[int] = Field(description="Numéros (à partir de 0) des scènes dont la voix dit cette information.")


class DurationFit(BaseModel):
    """Claude's honest judgement: does this subject fit in the duration asked? (written before the script)."""

    needed_seconds: tuple[int, int] = Field(
        description=(
            "Durée qu'il faut pour raconter CLAIREMENT cette histoire, toutes les informations indispensables dites."
        )
    )
    verdict: Literal["ok", "too_long", "too_short"] = Field(description="Ce sujet par rapport à la durée demandée.")
    reason: str = Field(description="En une phrase, en français : pourquoi.")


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
    title: str = Field(description="Titre provisoire : court, exact, mots simples, sans donner la chute, sans emoji.")
    hook: str = Field(description="Phrase d'accroche très courte, reprise au début de la première scène.")
    setting: str = Field(
        description="En anglais : époque et lieu de l'histoire (ex : 'England, 1936, royal palaces, London streets')."
    )
    setting_fr: str = Field("", exclude=True, description="La traduction en français de `setting`.")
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
    # Optional for the scripts written before it; a script written by Claude must have it (``plan_problems``).
    plan: ScriptPlan | None = Field(
        default=None,
        description="Obligatoire, rempli AVANT les scènes : les quatre idées qui retiennent après l'accroche.",
    )
    scenes: list[Scene] = Field(description="Scènes dans l'ordre de lecture.")
    description: str = Field(description="Légende de publication (1 à 2 phrases, sans hashtags).")
    hashtags: list[str] = Field(description="3 à 6 hashtags pertinents, sans le caractère #.")


_AUDIO_TAG = re.compile(r"\s*\[[^\]]*\]")


def spoken_words(text: str) -> list[str]:
    """The words the voice reads: audio tags such as ``[sighs]`` are directions, not words."""
    return _AUDIO_TAG.sub("", text).split()


def hook_word_count(text: str) -> int:
    """The words of an accroche: the « ? » or « : » that French writes apart is not one of them (#442)."""
    return sum(any(c.isalnum() for c in word) for word in spoken_words(text))


def word_count(script: Script) -> int:
    return sum(len(spoken_words(scene.text)) for scene in script.scenes)


def estimated_duration(script: Script, settings: Settings) -> float:
    """Spoken duration estimated from the number of words."""
    return word_count(script) / settings.project.words_per_second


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
