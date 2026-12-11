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

from . import run_state as rs
from .config import Settings
from .llm import LLMClient
from .motion_writer import write_json_atomic
from .script_models import spoken_words

IssueKind = Literal["who", "missing_link", "unknown_word", "hook_payoff", "misleading", "other"]

KIND_LABELS: dict[str, str] = {
    "who": "personne floue",
    "missing_link": "lien manquant",
    "unknown_word": "mot inconnu",
    "hook_payoff": "chute ou accroche",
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
            "misleading : le titre affirme ce que la voix ne dit pas, ou l'accroche promet ou exagère ce que la suite "
            "contredit ; other : tout autre flou."
        )
    )
    explanation: str = Field(description="Ce qu'un spectateur ne comprend pas, en une phrase.")
    suggestion: str = Field(description="Ce qu'il faudrait dire pour que ce soit clair, en une phrase.")


class Review(BaseModel):
    summary: str = Field(
        description="L'histoire telle que tu l'as comprise en n'entendant que la voix, en 2 ou 3 phrases."
    )
    issues: list[ReviewIssue] = Field(description="Les vrais problèmes de compréhension. Liste vide si tout est clair.")
    clear: bool = Field(description="true si un spectateur comprend l'histoire sans effort.")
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
