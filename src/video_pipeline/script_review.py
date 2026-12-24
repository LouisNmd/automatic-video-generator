"""« Naive viewer » reading of a script: does the voice alone make the story understood?

``validate_script`` checks the form and the fact-check checks the truth; neither checks that a viewer who knows
nothing about the subject can follow. The reviewer reads **only the spoken texts** (no shots, no title, no topic,
no plan): it discovers the video the way a viewer does, and reports who is unclear, missing links, unknown
words and a payoff that does not answer the hook. The plan of the story (``essentials``) is shown to it only
after it has said what it understood, to learn which planned information did not get through.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from .core import run_state as rs
from .core.config import Settings
from .core.script_models import spoken_words
from .llm import LLMClient
from .motion_writer import write_json_atomic

IssueKind = Literal[
    "who",
    "missing_link",
    "unknown_word",
    "hook_payoff",
    "hook_question",
    "hook_silent",
    "hook_untrue",
    "hook_school",
    "misleading",
    "other",
]

KIND_LABELS: dict[str, str] = {
    "who": "personne floue",
    "missing_link": "lien manquant",
    "unknown_word": "mot inconnu",
    "hook_payoff": "chute ou accroche",
    "hook_question": "accroche : explique déjà tout",
    "hook_silent": "accroche incompréhensible sans le son",
    "hook_school": "l'accroche est une question de cours",
    "hook_untrue": "accroche inexacte",
    "misleading": "titre ou accroche trompeur",
    "other": "autre",
}


class ReviewIssue(BaseModel):
    scene: int = Field(description="Numéro de la scène (à partir de 0) où le problème se pose.")
    kind: IssueKind = Field(
        description=(
            "who : on ne sait pas de qui on parle ; missing_link : un lien de cause ou de suite manque ; "
            "unknown_word : un mot que le grand public ne connaît pas n'est pas expliqué ; "
            "hook_payoff : l'accroche ou la chute ne se rattache pas au récit ; "
            "hook_question : l'accroche donne déjà le comment ou le pourquoi, ou n'ouvre aucune question ; "
            "hook_silent : l'accroche ne se comprend pas lue seule, sans le son ; "
            "hook_untrue : l'accroche dit autre chose que ce que le récit raconte ; "
            "misleading : le titre affirme ce que la voix ne dit pas, ou l'accroche promet ou exagère ce que la suite "
            "contredit ; other : tout autre flou."
        )
    )
    explanation: str = Field(description="Ce qu'un spectateur ne comprend pas, en une phrase.")
    suggestion: str = Field(description="Ce qu'il faudrait dire pour que ce soit clair, en une phrase.")


class HookCheck(BaseModel):
    """One yes/no question about the hook, with what is wrong and what to say instead when the answer is no."""

    ok: bool = Field(description="true si la réponse à la question est oui.")
    problem: str = Field(default="", description="Si non : ce qui ne va pas, en une phrase. Sinon vide.")
    suggestion: str = Field(default="", description="Si non : ce qu'il faudrait dire à la place. Sinon vide.")


class HookReading(BaseModel):
    """The scroll test of the hook (the first sentence of scene 0), answered in the same reading (ticket #109)."""

    single_question: HookCheck = Field(
        description=(
            "L'accroche, affirmation ou question, laisse-t-elle ouvert le comment ou le pourquoi ? (dire l'issue est "
            "permis, donner l'explication ou la ruse ne l'est pas)"
        )
    )
    without_sound: HookCheck = Field(
        description=(
            "Lue seule, comme un sous-titre sans le son, l'accroche se comprend-elle : ce qu'elle a d'extraordinaire "
            "est nommé, rien n'est supposé connu, chaque mot n'a qu'un sens ?"
        )
    )
    not_school_question: HookCheck | None = Field(
        default=None,
        description=(
            "Sent-on une histoire vraie, et non un cours, une vidéo de sciences ou une question de cours (définition, "
            "origine, culture générale) ?"
        ),
    )
    true_as_said: HookCheck = Field(
        description=(
            "Le récit qui suit confirme-t-il l'accroche telle qu'elle est dite (rien d'exagéré ni de contredit) ?"
        )
    )


HOOK_KINDS: dict[str, str] = {
    "single_question": "hook_question",
    "without_sound": "hook_silent",
    "true_as_said": "hook_untrue",
    "not_school_question": "hook_school",
}


class Review(BaseModel):
    summary: str = Field(
        description="L'histoire telle que tu l'as comprise en n'entendant que la voix, en 2 ou 3 phrases."
    )
    issues: list[ReviewIssue] = Field(description="Les vrais problèmes de compréhension. Liste vide si tout est clair.")
    clear: bool = Field(description="true si un spectateur comprend l'histoire sans effort.")
    hook: HookReading | None = Field(
        default=None,
        description=(
            "Le test de l'accroche (première phrase de la scène 0) : une seule question, compréhensible sans le "
            "son, vraie telle qu'elle est dite."
        ),
    )
    missed_essentials: list[int] = Field(
        default_factory=list,
        description=(
            "Numéros (à partir de 0) des informations de la liste fournie en second que tu N'AVAIS PAS comprises "
            "d'après la voix seule. Liste vide si aucune liste n'est fournie ou si tout est passé."
        ),
    )


class ReviewRecord(BaseModel):
    """``review.json``: the last reading, the fingerprint of the texts it read and whether a rewrite followed."""

    review: Review
    texts_hash: str
    #: True when the script was rewritten after a first reading (the reading kept is the second one).
    rewritten: bool = False

    @classmethod
    def load(cls, path: Path) -> ReviewRecord | None:
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, path: Path) -> None:
        write_json_atomic(path, self.model_dump())

    @property
    def has_findings(self) -> bool:
        return bool(self.review.issues or self.review.missed_essentials)


def spoken_texts(script: dict[str, Any]) -> list[str]:
    """The text each scene's voice reads, without audio tags."""
    return [" ".join(spoken_words(str(scene.get("text", "")))) for scene in script.get("scenes", [])]


def texts_hash(script: dict[str, Any]) -> str:
    """Fingerprint of what the reviewer read: a change of a spoken text or of the title makes the reading outdated."""
    title = str(script.get("title", "")).strip()
    read: list[str] = [*spoken_texts(script), *([f"titre : {title}"] if title else [])]
    return hashlib.sha256(json.dumps(read, ensure_ascii=False).encode("utf-8")).hexdigest()


SYSTEM = (
    "Tu découvres cette vidéo sans rien savoir du sujet. Tu n'entends que la voix : aucune image ne montre de "
    "texte, aucun nom ni date n'apparaît à l'écran. Ce qui n'est pas dit n'existe pas pour toi.\n\n"
    "Lis les scènes dans l'ordre, comme un spectateur qui écoute une seule fois, et dis honnêtement ce que tu as "
    "compris. Signale seulement les VRAIS problèmes de compréhension : une personne ou un groupe dont on ne sait pas "
    "qui c'est (ou deux groupes différents qui portent le même nom), un pronom qui renvoie à la mauvaise personne, "
    "un lien de cause ou de suite qui manque ou qui est faux (« Pourtant » ou « Mais » qui ne s'oppose à rien, "
    "« Du coup » sans cause dite avant : classe-le « missing_link » et écris par exemple « « Pourtant » ne s'oppose à "
    "rien »), un mot que le "
    "grand public ne connaît pas et que personne n'explique, un enjeu jamais dit, une chute qui ne répond pas à "
    "l'accroche ou qui conclut sans que le récit l'ait raconté. N'invente pas de problème : le style, le rythme et "
    "l'exactitude des faits ne sont pas ton sujet. Pour chaque problème, donne la scène, ce qui n'est pas compris "
    "et ce qu'il faudrait dire.\n\n"
    "Test de l'accroche (première phrase de la scène 0), à remplir dans `hook` : sur un fil défilant, le "
    "spectateur décide en quelques secondes, souvent sans le son. Réponds oui ou non, honnêtement : "
    "1) affirmation ou question, l'accroche laisse-t-elle ouvert le comment ou le pourquoi ? (dire l'issue est "
    "permis ; donner l'explication ou la ruse : non) ; 2) lue seule, comme un sous-titre, se comprend-elle : ce "
    "qu'elle a d'extraordinaire est nommé, rien n'est supposé connu ? ; 3) le récit qui suit la confirme-t-il "
    "telle qu'elle est dite, sans exagération, durée trompeuse, « comment » laissé sans explication ni contradiction ? "
    "Tu ne vérifies pas les faits eux-mêmes : seulement l'accord entre l'accroche et le récit.\n\n"
    "Honnêteté : si le titre de la vidéo t'est donné après les scènes, il affirme peut-être plus que ce que la voix "
    "dit. Signale en « misleading » (scène 0) un titre qui affirme un fait que la voix ne dit pas ou dit autrement, "
    "ou qui promet plus que la vidéo ne tient. Signale aussi en « misleading » (scène de l'accroche) une accroche "
    "qui exagère ce que la suite contredit, qui promet une chose que la vidéo ne donne pas, qui annonce une suite "
    "(« partie 2 ») ou qui présente comme un fait ce que le récit dit être une légende. Ne juge pas l'exactitude "
    "des faits : seulement ce que la voix dit et ce que le titre et l'accroche en promettent.\n\n"
    "Réponds d'abord au résumé de l'histoire telle que tu l'as comprise, puis aux problèmes. Si une liste "
    "d'informations est fournie après les scènes, elle vient du plan de l'auteur : tu ne l'avais pas. Indique "
    "seulement celles que tu n'avais PAS comprises en n'écoutant que la voix."
)


def hook_issues(review: Review) -> None:
    """Turn a « no » of the hook test into an issue of scene 0 (like any other point of the reading).

    The answer of the reader is kept as it is in ``review.hook``; an issue of the same kind that the reader already
    listed is not repeated.
    """
    if review.hook is None:
        return
    already = {issue.kind for issue in review.issues if issue.scene == 0}
    for field, kind in HOOK_KINDS.items():
        check: HookCheck | None = getattr(review.hook, field)
        if check is None or check.ok or kind in already:
            continue
        review.issues.append(
            ReviewIssue(
                scene=0,
                kind=kind,  # type: ignore[arg-type]
                explanation=check.problem.strip() or KIND_LABELS[kind],
                suggestion=check.suggestion.strip() or "Réécris l'accroche.",
            )
        )


class ScriptReviewer:
    """One Claude call that reads the spoken texts and answers as a viewer."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def review(self, script: dict[str, Any]) -> Review:
        """Read ``script`` as a viewer. Nothing but the spoken texts (and, last, the plan) is sent."""
        scenes = spoken_texts(script)
        message = "Voici la voix de la vidéo, scène par scène (numérotées à partir de 0) :\n\n" + "\n".join(
            f"Scène {i} : {text}" for i, text in enumerate(scenes)
        )
        blocks: list[dict[str, Any]] = [{"type": "text", "text": message}]
        essentials = [str(e.get("fact", "")) for e in script.get("essentials", []) if isinstance(e, dict)]
        if essentials:
            blocks.append(
                {
                    "type": "text",
                    "text": (
                        "Informations du plan de l'auteur (numérotées à partir de 0). Réponds d'abord au résumé "
                        "et aux problèmes, puis indique dans missed_essentials celles que tu n'avais PAS "
                        "comprises :\n" + "\n".join(f"{i} : {fact}" for i, fact in enumerate(essentials))
                    ),
                }
            )
        title = str(script.get("title", "")).strip()
        if title:
            blocks.append(
                {
                    "type": "text",
                    "text": f"Titre affiché avec la vidéo : « {title} ». Dis si la voix le justifie (voir « Honnêteté »).",  # noqa: E501
                }
            )
        review = self.llm.parse(SYSTEM, blocks, Review, model=self.settings.review.model)
        count = len(scenes)
        review.issues = [issue for issue in review.issues if 0 <= issue.scene < count]
        review.missed_essentials = sorted({i for i in review.missed_essentials if 0 <= i < len(essentials)})
        hook_issues(review)
        review.clear = review.clear and not review.issues and not review.missed_essentials
        return review

    def record(self, script: dict[str, Any], run_dir: Path, rewritten: bool = False) -> ReviewRecord:
        """Review ``script`` and save ``review.json`` in ``run_dir``."""
        record = ReviewRecord(review=self.review(script), texts_hash=texts_hash(script), rewritten=rewritten)
        record.save(run_dir / rs.REVIEW)
        logger.info(
            f"Relecture : {len(record.review.issues)} point(s) flou(s), "
            f"{len(record.review.missed_essentials)} information(s) du plan non retrouvée(s)"
        )
        return record
