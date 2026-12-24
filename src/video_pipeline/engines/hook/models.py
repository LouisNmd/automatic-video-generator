"""What the hook engine reads, writes and keeps: its candidates, their judgements and hook.json."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ...core import run_state as rs
from ...core.files import write_json_atomic
from ...core.script_models import Shot, Staging

Family = Literal[
    "defies_sense",
    "strange_gesture",
    "impossible_figure",
    "contradiction",
    "effect_before_cause",
    "imminent_danger",
    "mysterious_object",
    "hidden_intent",
]


FAMILIES: tuple[str, ...] = (
    "defies_sense",
    "strange_gesture",
    "impossible_figure",
    "contradiction",
    "effect_before_cause",
    "imminent_danger",
    "mysterious_object",
    "hidden_intent",
)


FAMILY_LABELS: dict[str, str] = {
    "defies_sense": "geste qui défie le bon sens",
    "strange_gesture": "geste étrange",
    "impossible_figure": "chiffre impossible",
    "contradiction": "contradiction",
    "effect_before_cause": "effet avant la cause",
    "imminent_danger": "danger imminent",
    "mysterious_object": "objet mystérieux",
    "hidden_intent": "intention cachée",
    "current": "accroche actuelle du script",
}


Form = Literal["question", "statement"]


#: Where a candidate stopped.
Stage = Literal["filters", "editor", "viewer", "author", "ranking"]


class HookError(RuntimeError):
    """The engine cannot run (no fact-check yet, no usable answer): French message, the script is untouched."""


class Edit(BaseModel):
    """A change asked of the script so that the story answers the hook."""

    scene: int = Field(description="Numéro de la scène (à partir de 0) à retoucher.")
    before: str = Field(description="Le passage actuel (recopié), ou vide pour un ajout.")
    after: str = Field(description="Le passage retouché, en français oral.")
    essential: bool = Field(description="true si l'accroche ne tient pas sans cette retouche.")


class Evidence(BaseModel):
    """Where the script says what the hook shows (#370)."""

    scene: int = Field(description="Numéro de la scène (à partir de 0) où la voix le dit.")
    passage: str = Field(description="Le passage de cette scène, recopié mot pour mot.")


class Candidate(BaseModel):
    text: str = Field(description="L'accroche : une seule phrase en français oral, lue par la voix.")
    family: Family = Field(
        description=(
            "defies_sense : un personnage fait quelque chose qui défie le bon sens, sans que l'on sache pourquoi ni "
            "comment ; strange_gesture ; impossible_figure ; contradiction ; effect_before_cause ; imminent_danger ; "
            "mysterious_object ; hidden_intent : l'intention cachée d'un geste."
        )
    )
    form: Form = Field(description="question : une question directe ; statement : une affirmation.")
    claim_scene: int = Field(description="Scène (à partir de 0) de l'affirmation de la liste dont l'accroche part.")
    claim: str = Field(description="L'affirmation d'origine, recopiée de la liste fournie.")
    script_evidence: Evidence = Field(description="Le passage du récit qui dit ce que l'accroche montre.")
    shot: Shot = Field(description="Le plan de la scène 0 : l'image que cette accroche montre.")
    staging: Staging = Field(description="La mise en scène de la scène 0 pour le moteur 2D.")
    sound: str = Field(description="En anglais : le bruit lié à l'action, ou vide.")
    image_fr: str = Field(
        default="",
        description="En français : ce que le spectateur voit sur la première image, en une phrase, sans jargon.",
    )
    sound_fr: str = Field(default="", description="En français : le bruit prévu, en quelques mots, ou vide.")
    open_question: str = Field(description="La question que le spectateur se pose après l'accroche, en une phrase.")
    answered_in_scene: int = Field(description="Numéro de la scène (à partir de 0) qui répond à cette question.")
    edits: list[Edit] = Field(default_factory=list, description="Retouches demandées au script. Liste vide si aucune.")


class CandidateBatch(BaseModel):
    # Written before the candidates (#442): the model looks for the strongest fact first.
    strongest_fact: str = Field(description="LE fait du récit qu'une personne d'aujourd'hui croirait impossible.")
    broken_belief: str = Field(description="L'évidence du spectateur que ce fait contredit.")
    candidates: list[Candidate]


class EditedHook(BaseModel):
    id: int = Field(description="Le numéro de l'accroche relue.")
    dropped: bool = Field(description="true si l'accroche est écartée.")
    reason: str = Field(default="", description="Si dropped : pourquoi, en une phrase. Sinon vide.")
    rewrite: str = Field(default="", description="Si gardée : la phrase réécrite, ou l'originale. Sinon vide.")


class EditorReview(BaseModel):
    """The separate reader (#442): it gets the story and the sentences, never the author's instructions."""

    hooks: list[EditedHook]


class ViewerReading(BaseModel):
    """What a viewer who has only the sentence and the image understands and wonders."""

    who: str = Field(description="Qui est dans la phrase ? Une courte description.")
    unidentified_people: int = Field(
        description="Nombre de personnes ou de groupes de la phrase que tu es incapable d'identifier (« il », « ils »)."
    )
    question: str = Field(description="La question que tu te poses. Vide si aucune.")
    imagined_ending: str = Field(description="La fin que tu imagines, en une phrase.")
    guess_from_image_alone: str = Field(description="Ce que tu devines avec l'image SEULE, sans la phrase.")
    humor: bool = Field(
        description=(
            "true seulement si la phrase fait une blague, un jeu de mots ou un trait d'esprit. Un fait cocasse ou "
            "absurde raconté sérieusement n'en est pas."
        )
    )
    anachronistic_country: bool = Field(
        description="true si un nom de pays actuel désigne un territoire ancien (anachronisme)."
    )
    school_question: bool = Field(
        default=False,
        description=(
            "true si c'est une question de cours : une définition, une origine ou une connaissance générale "
            "(« qu'est-ce que… ? », « d'où vient… ? », « à quoi sert… ? »)."
        ),
    )
    clumsy: bool = Field(
        default=False, description="true si la phrase est lourde ou peu naturelle quand on la dit à voix haute."
    )
    clumsy_word: str = Field(default="", description="Si clumsy : le mot ou le passage qui gêne. Sinon vide.")
    ordinary_event: bool = Field(
        default=False,
        description=(
            "true si un évènement banal peut donner exactement cette phrase : rien d'extraordinaire n'y est nommé."
        ),
    )
    ordinary_event_which: str = Field(default="", description="Si ordinary_event : lequel. Sinon vide.")
    sounds_like_lesson: bool = Field(
        default=False,
        description="true si on croit à une vidéo de sciences ou de conseils plutôt qu'à une histoire vraie.",
    )
    misleading_word: bool = Field(
        default=False,
        description=(
            "true seulement si un mot fait comprendre une autre histoire que celle de la phrase. Un mot surprenant, "
            "fort ou imagé n'est pas trompeur."
        ),
    )
    misleading_word_which: str = Field(default="", description="Si misleading_word : ce mot. Sinon vide.")
    unclear_link: bool = Field(
        default=False, description="true si les deux parties de la phrase semblent sans rapport."
    )
    unknown_reference: bool = Field(
        default=False,
        description=(
            "true seulement si la phrase est incompréhensible sans connaître déjà quelqu'un ou quelque chose (« le "
            "roi » sans dire lequel ni rien montrer). « Ce médecin » ou « cette femme », montrés par l'image, ne "
            "comptent pas."
        ),
    )
    unknown_reference_which: str = Field(default="", description="Si unknown_reference : laquelle. Sinon vide.")
    ordinary_answer: bool = Field(
        default=False, description="true si c'est une question à laquelle une réponse banale vient aussitôt."
    )
    ordinary_answer_which: str = Field(default="", description="Si ordinary_answer : cette réponse. Sinon vide.")
    flat: bool = Field(default=False, description="true si la phrase explique tout sans rien faire ressentir.")


class AuthorCheck(BaseModel):
    """The author, who knows the story, checks the candidate against it."""

    ending_matches_payoff: bool = Field(description="true si la fin imaginée par le spectateur est la vraie chute.")
    image_gives_payoff: bool = Field(description="true si ce que l'image seule fait deviner est la vraie chute.")
    shows_cause: bool = Field(
        description="true si la phrase ou l'image montre la CAUSE de l'acte, alors que c'est la question ouverte."
    )
    false_alone: bool = Field(
        description="true si quelqu'un qui ne verrait que l'accroche croirait quelque chose de faux."
    )
    answered_in_story: bool = Field(description="true si le récit actuel contient la réponse à la question ouverte.")
    answered_with_edits: bool = Field(
        description="true si le récit contient la réponse une fois les retouches proposées appliquées."
    )
    explanation_given: bool = Field(
        default=False,
        description=(
            "true si la phrase donne le COMMENT, le POURQUOI ou la ruse : il n'y a plus rien à découvrir. Dire "
            "l'issue, ou un acte et son but, ne suffit pas."
        ),
    )
    weaker_fact: bool = Field(
        default=False, description="true si le récit contient un fait nettement plus surprenant que celui de la phrase."
    )
    weaker_fact_which: str = Field(default="", description="Si weaker_fact : ce fait. Sinon vide.")
    side_subject: bool = Field(
        default=False, description="true si la phrase porte sur un point secondaire de la vidéo."
    )
    unkept_promise: bool = Field(
        default=False,
        description="true si une question en « comment » ou « pourquoi » annonce une explication absente du récit.",
    )
    misleading_time: bool = Field(
        default=False, description="true si la phrase trompe sur la durée ou l'enchaînement des évènements."
    )
    adds_detail: bool = Field(
        default=False,
        description="true si l'accroche cite un nom, un nombre, un lieu, un geste ou un objet qu'aucune scène ne dit.",
    )
    edits_add_fact: bool = Field(
        default=False, description="true si une retouche proposée ajoute un fait que le récit ne dit pas."
    )
    note: str = Field(default="", description="Une phrase qui explique le refus, s'il y en a un.")


class PairChoice(BaseModel):
    stays: Literal["A", "B"] = Field(description="Laquelle te surprend le plus ?")
    reason: str = Field(default="", description="En une phrase.")


class MaterialItem(BaseModel):
    scene: int
    claim: str
    verdict: str
    explanation: str = ""


class HookEntry(BaseModel):
    """One candidate, with why it was kept or refused (``hook.json`` explains every decision)."""

    id: int
    source: Literal["current", "new"] = "new"
    text: str
    #: What the author wrote and what the separate reader proposed (#442); ``text`` is the one that is used.
    original: str = ""
    rewrite: str = ""
    family: str
    form: str
    claim_scene: int = 0
    claim: str = ""
    claim_verdict: str = ""
    script_evidence: Evidence | None = None
    shot: Shot
    staging: Staging
    sound: str = ""
    #: The first image and the noise in French, for the person who chooses (the English ones feed the drawing).
    image_fr: str = ""
    sound_fr: str = ""
    open_question: str = ""
    answered_in_scene: int = 0
    edits: list[Edit] = Field(default_factory=list)
    #: ``refused`` (with ``stage`` and ``reasons``), ``kept`` (survived but is not a finalist) or ``finalist``.
    status: Literal["refused", "kept", "finalist"] = "kept"
    stage: Stage = "filters"
    reasons: list[str] = Field(default_factory=list)
    viewer: ViewerReading | None = None
    author: AuthorCheck | None = None
    #: Pairwise points (2 for a win in both orders, 1 per win otherwise); None when not ranked.
    points: int | None = None
    rank: int | None = None


class HookResult(BaseModel):
    """``hook.json``: the finalists, every refusal with its reason, and the fingerprints of what was read."""

    script_hash: str
    factcheck_hash: str
    max_hook_words: int
    material: list[MaterialItem] = Field(default_factory=list)
    entries: list[HookEntry] = Field(default_factory=list)
    finalists: list[int] = Field(default_factory=list)
    weak_subject: bool = False
    #: What the candidates were written from (#442); empty in older files.
    strongest_fact: str = ""
    broken_belief: str = ""
    #: How many candidates each reason refused: to watch the new rules, never to block.
    refusal_counts: dict[str, int] = Field(default_factory=dict)
    reason: str = ""
    warnings: list[str] = Field(default_factory=list)

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / rs.HOOK, self.model_dump())

    @classmethod
    def load(cls, run_dir: Path) -> HookResult | None:
        """The last search, or None when there is none or it cannot be read (:meth:`unreadable` tells them apart)."""
        try:
            return cls.model_validate_json((run_dir / rs.HOOK).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @classmethod
    def unreadable(cls, run_dir: Path) -> str:
        """Why ``hook.json`` cannot be read; empty when it is read or absent. A paid search is never « not made »."""
        if not (run_dir / rs.HOOK).exists():
            return ""
        try:
            cls.model_validate_json((run_dir / rs.HOOK).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return str(e)
        return ""
