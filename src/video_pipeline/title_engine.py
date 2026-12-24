"""The title engine (#425): pairs of a YouTube title and a thumbnail text, written, filtered and judged twice.

Three grouped Claude calls, never one per candidate:

1. an **author** writes pairs, each with the passage of the script it rests on;
2. a **cold reader** gets the pairs and nothing else (no script, no subject, no passage): what does he understand, would
   a French speaker say it, what does a number count? Kept apart on purpose: a judge who knows the story understands
   everything;
3. the **author** reads the survivors again with the script and the facts: false, exaggerated, beside the point or
   giving the ending away is dropped; the rest is ranked.

Free filters run before any judge. It writes ``titles.json`` and never changes the script: the person chooses. No
score and no promise of views. A failed judge stops the search: pairs that were not judged are never shown.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar

from loguru import logger
from pydantic import BaseModel, Field

from .core import costs
from .core import run_state as rs
from .core.config import Settings
from .core.script_models import Script, spoken_words
from .fact_checker import FactCheckReport
from .hook_engine import EMPTY_ANNOUNCES, LEGEND, NEAR_DUPLICATE, unsaid_details
from .llm import LLMClient
from .motion_writer import write_json_atomic

__all__ = ["TitleError", "TitlesFile", "filter_problems", "read_titles", "run_titles"]

TITLES_FILE = "titles.json"
#: Title: aimed length (a phone may cut beyond it) and the most a proposal may have. A typed title is never refused.
AIMED_CHARS = 40
MAX_CHARS = 60
THUMBNAIL_WORDS = (2, 5)
THUMBNAIL_CHARS = 40
FINALISTS = 3
#: Searches kept in the file, the newest last.
MAX_SEARCHES = 5
MAX_ANSWER_TOKENS = 8000

Angle = Literal["common_error", "strange_object", "consequence", "gesture", "figure", "question"]
ANGLE_LABELS: dict[str, str] = {
    "common_error": "erreur commune",
    "strange_object": "objet étrange",
    "consequence": "conséquence",
    "gesture": "geste",
    "figure": "chiffre",
    "question": "question",
}
MAX_QUESTIONS = 2

_STOPWORDS = frozenset(
    re.findall(
        r"\w+",
        "a au aux avec ce ces cet cette comme d dans de des du elle elles en est et eu il ils je l la le les leur lui "
        "ma mais me mes mon n ne nous on ont ou par pas plus pour qu que qui s sa sans se ses si son sont sous sur ta "
        "te tes ton tu un une vos votre vous y ça ca cela ceci dont fait été ete être etre avait avaient",
    )
)
#: Words of empty announces, besides those of the hook engine.
_EMPTY = re.compile(r"incroyable|choquant|vous n['’]allez pas|la suite|partie \d|vous ne devinerez", re.IGNORECASE)
_THOUSANDS = re.compile(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))")


_Answer = TypeVar("_Answer", bound=BaseModel)


class TitleError(RuntimeError):
    """The search cannot run or a judge failed: French message, nothing is changed."""


# ------------------------------------------------------------------ what the model writes and answers


class Candidate(BaseModel):
    title: str = Field(description="Le titre YouTube proposé, en français.")
    thumbnail: str = Field(description="Le texte à écrire sur la miniature : 2 à 5 mots, sans point final.")
    angle: Angle
    scene: int = Field(description="Numéro (à partir de 0) de la scène qui dit ce que la paire montre.")
    passage: str = Field(description="Le passage de cette scène, recopié mot pour mot.")


class CandidateBatch(BaseModel):
    pairs: list[Candidate]


class ColdReading(BaseModel):
    id: int
    title_meaning: str = Field(description="Ce que tu comprends du titre seul, en une phrase.")
    title_obscure: str = Field(description="Ce qui reste obscur dans le titre, ou vide.")
    title_natural: bool = Field(description="Un Français le dirait-il ainsi à voix haute ?")
    thumbnail_meaning: str = Field(description="Ce que tu comprends du texte de miniature, lu avec son titre.")
    thumbnail_obscure: str = Field(description="Ce qui reste obscur, ou vide.")
    thumbnail_natural: bool = Field(description="Un Français le dirait-il ainsi à voix haute ?")
    unexplained_number: str = Field(description="Un chiffre dont la paire ne dit pas ce qu'il compte, ou vide.")


class ColdBatch(BaseModel):
    readings: list[ColdReading]


class Verdict(BaseModel):
    id: int
    keep: bool
    reason: str = Field(description="Si écartée : faux, exagéré, détail accessoire ou donne la chute. Sinon vide.")
    quality: int = Field(description="De 1 (faible) à 3 (très bon).")
    rank: int = Field(description="Classement parmi les paires gardées, 1 = la meilleure.")


class VerdictBatch(BaseModel):
    verdicts: list[Verdict]


# ------------------------------------------------------------------ the file


class Pair(BaseModel):
    id: int
    title: str
    thumbnail: str
    angle: str = ""


class Refused(BaseModel):
    title: str
    thumbnail: str
    stage: Literal["filters", "reader", "author"]
    reason: str


class Search(BaseModel):
    at: str
    text_hash: str
    finalists: list[Pair] = Field(default_factory=list)
    refused: list[Refused] = Field(default_factory=list)


class Chosen(BaseModel):
    """What the person picked. The title is in ``script.json``; the thumbnail text is read from here (#424)."""

    title: str | None = None
    thumbnail: str | None = None


class TitlesFile(BaseModel):
    searches: list[Search] = Field(default_factory=list)
    chosen: Chosen = Field(default_factory=Chosen)

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / TITLES_FILE, self.model_dump(mode="json"))


def read_titles(run_dir: Path) -> TitlesFile:
    """The file of a run; empty when there is none or it cannot be read."""
    try:
        return TitlesFile.model_validate_json((run_dir / TITLES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return TitlesFile()


def story_of(script: Script) -> list[str]:
    return [" ".join(spoken_words(scene.text)) for scene in script.scenes]


def text_hash(script: Script) -> str:
    """Of the spoken texts: the search is said to be old when they change."""
    return hashlib.sha256(json.dumps(story_of(script), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ free filters


def _plain(text: str) -> str:
    text = text.replace("’", "'").lower()
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _plain(_THOUSANDS.sub("", text))) if w not in _STOPWORDS}


def _words(text: str) -> list[str]:
    """Words as counted on a thumbnail: « 2 000 » is one, punctuation alone is none."""
    return [w for w in _THOUSANDS.sub("", text).split() if re.search(r"\w", w)]


def _decorated(text: str, story: str) -> list[str]:
    problems: list[str] = []
    if any(unicodedata.category(c) == "So" or 0x1F000 <= ord(c) <= 0x1FAFF for c in text):
        problems.append("emoji")
    if "#" in text:
        problems.append("hashtag")
    if any(c in text for c in '«»“”"'):
        problems.append("guillemets décoratifs")
    said = set(re.findall(r"\b[^\W\d_]{2,}\b", story))
    shouted = [w for w in re.findall(r"\b[^\W\d_]{2,}\b", text) if w.isupper() and w not in said]
    if shouted:
        problems.append(f"mot tout en capitales : {', '.join(shouted)}")
    return problems


def _claim_problems(candidate: Candidate, report: FactCheckReport | None) -> list[str]:
    if report is None:
        return []
    verdicts = {c.verdict for c in report.checks if c.scene == candidate.scene}
    if "false" in verdicts:
        return ["s'appuie sur une scène dont une affirmation est fausse"]
    if "doubtful" in verdicts and not any(phrase in _plain(candidate.title) for phrase in LEGEND):
        return ["affirmation douteuse : le titre doit dire « selon la légende » ou équivalent"]
    return []


def filter_problems(
    candidate: Candidate, script: Script, report: FactCheckReport | None, earlier: list[str]
) -> list[str]:
    """Why a pair is refused before any judge is paid (French), empty when it passes. ``earlier``: kept titles."""
    story = story_of(script)
    said = " ".join(story)
    title, thumbnail = candidate.title.strip(), candidate.thumbnail.strip()
    problems: list[str] = []
    if not title or not thumbnail:
        return ["titre ou texte vide"]
    if len(title) > MAX_CHARS:
        problems.append(f"titre de {len(title)} caractères, maximum {MAX_CHARS}")
    count = len(_words(thumbnail))
    low, high = THUMBNAIL_WORDS
    if not low <= count <= high:
        problems.append(f"miniature de {count} mot(s), il en faut {low} à {high}")
    if len(thumbnail) > THUMBNAIL_CHARS:
        problems.append(f"miniature de {len(thumbnail)} caractères, maximum {THUMBNAIL_CHARS}")
    if thumbnail.endswith(".") and not thumbnail.endswith("..."):
        problems.append("point final sur la miniature")
    for text in (title, thumbnail):
        problems += _decorated(text, said)
        if EMPTY_ANNOUNCES.search(text) or _EMPTY.search(text):
            problems.append("annonce vide ou suite annoncée")
    joined = [_THOUSANDS.sub("", t) for t in story]
    unsaid = unsaid_details(_THOUSANDS.sub("", title), joined) + unsaid_details(_THOUSANDS.sub("", thumbnail), joined)
    if unsaid:
        problems.append(f"absent du script : {', '.join(sorted(set(unsaid)))}")
    wanted = " ".join(re.findall(r"[a-z0-9]+", _plain(candidate.passage)))
    if (
        not wanted
        or not 0 <= candidate.scene < len(story)
        or f" {wanted} " not in f" {' '.join(re.findall(r'[a-z0-9]+', _plain(story[candidate.scene])))} "
    ):
        problems.append("le passage cité n'est pas dans la scène indiquée")
    problems += _claim_problems(candidate, report)
    words = _content_words(title)
    ending = set().union(*[_content_words(t) for t, s in zip(story, script.scenes, strict=True) if s.beat == "payoff"])
    if words and ending and words <= ending:
        problems.append("le titre donne la chute")
    if words and len(words & _content_words(thumbnail)) * 2 >= len(words):
        problems.append("la miniature répète le titre")
    for other in earlier:
        theirs = _content_words(other)
        if len(words & theirs) / max(1, min(len(words), len(theirs))) >= NEAR_DUPLICATE:
            problems.append("presque identique à un autre titre")
            break
    return list(dict.fromkeys(problems))


# ------------------------------------------------------------------ prompts (no judged example in any of them)

WRITE_SYSTEM = (
    "Tu écris des paires « titre YouTube + texte de miniature » pour une vidéo verticale courte sur un fait "
    "historique, racontée en français. Le titre et la miniature se voient ensemble : ils se complètent, ils ne "
    "répètent pas la même chose.\n\nRègles :\n"
    f"- Titre : vise {AIMED_CHARS} caractères, jamais plus de {MAX_CHARS}. Les mots importants au début. Exact.\n"
    f"- Miniature : {THUMBNAIL_WORDS[0]} à {THUMBNAIL_WORDS[1]} mots, casse normale, sans point final.\n"
    "- Compris seul : quelqu'un qui n'a pas vu la vidéo comprend chaque mot. Aucun raccourci qui ne s'éclaire "
    "qu'après avoir vu la scène.\n"
    "- Dit par un humain : une tournure que personne ne dirait à voix haute est mauvaise, même juste.\n"
    "- L'histoire, pas un détail : le texte porte sur le cœur du récit, pas sur une mesure ou un geste d'une scène.\n"
    "- Un chiffre a un sujet : on sait, dans la paire, ce qu'il compte. Jamais un chiffre ajouté pour en avoir un.\n"
    "- Ni vague, ni tout dit : ne donne jamais la chute.\n"
    "- Mots courants, phrase simple. Ni emoji, ni hashtag, ni guillemets, ni mot en capitales (sigles exceptés), "
    "ni annonce creuse, ni suite annoncée.\n"
    "- Aucun nom ni nombre que la voix ne dit pas. Une affirmation douteuse ne se dit qu'avec « selon la légende ».\n"
    f"- Varie les angles : {', '.join(ANGLE_LABELS.values())} ({MAX_QUESTIONS} questions au plus).\n"
    "- Pour chaque paire, cite la scène et le passage recopié qui l'appuient."
)

READER_SYSTEM = (
    "Tu es français, tu fais défiler des vidéos sur ton téléphone. Tu vois des titres et des textes de miniature de "
    "vidéos dont tu ne sais rien. Pour chaque paire, juge d'abord le titre seul, sans regarder la miniature, puis le "
    "texte de miniature lu avec son titre. Sois honnête et exigeant : dis ce que tu comprends, ce qui reste obscur, "
    "si un Français le dirait ainsi à voix haute, et si un chiffre reste sans sujet. Ne devine pas charitablement."
)

AUTHOR_SYSTEM = (
    "Tu es l'auteur de la vidéo : tu connais le récit et la vérification des faits. Parmi les paires proposées, "
    "écarte celles qui sont fausses, exagérées, portent sur un détail accessoire ou donnent la chute (même "
    "reformulée). Note et classe celles que tu gardes. Rends un verdict pour chaque paire."
)


def write_prompt(script: Script, report: FactCheckReport | None, settings: Settings) -> str:
    essentials = "\n".join(f"- {e.fact}" for e in script.essentials) or "aucun"
    facts = "\n".join(f"- scène {c.scene} [{c.verdict}] {c.claim}" for c in report.checks) if report else "aucune"
    story = "\n".join(f"Scène {i} : {t}" for i, t in enumerate(story_of(script)))
    return (
        f"Récit (voix) :\n{story}\n\nIndispensables :\n{essentials}\n\nVérification des faits :\n{facts}\n\n"
        f"Émotion visée : {script.emotion or 'non précisée'}\nAccroche : {script.hook}\n"
        f"Titre provisoire : {script.title}\n\nÉcris exactement {settings.titles.candidates} paires."
    )


def reader_prompt(pairs: list[tuple[int, Candidate]]) -> str:
    """The pairs and nothing else."""
    return "\n\n".join(f"Paire {i}\nTitre : {c.title}\nMiniature : {c.thumbnail}" for i, c in pairs)


def reader_problems(reading: ColdReading) -> list[str]:
    problems: list[str] = []
    for label, obscure, natural in (
        ("titre", reading.title_obscure, reading.title_natural),
        ("miniature", reading.thumbnail_obscure, reading.thumbnail_natural),
    ):
        if obscure.strip():
            problems.append(f"{label} obscur : {obscure.strip()}")
        if not natural:
            problems.append(f"{label} : tournure que personne ne dirait")
    if reading.unexplained_number.strip():
        problems.append(f"chiffre sans sujet : {reading.unexplained_number.strip()}")
    return problems


def pick(kept: list[tuple[Candidate, Verdict]]) -> list[Candidate]:
    """The best of different angles; at equal quality a title a phone may cut comes after."""
    ordered = sorted(kept, key=lambda cv: (-cv[1].quality, len(cv[0].title) > AIMED_CHARS, cv[1].rank))
    chosen: list[Candidate] = []
    for candidate, _ in ordered:
        if len(chosen) < FINALISTS and candidate.angle not in {c.angle for c in chosen}:
            chosen.append(candidate)
    return chosen


# ------------------------------------------------------------------ the search


def search(script: Script, report: FactCheckReport | None, settings: Settings, llm: LLMClient) -> Search:
    model = settings.titles.model

    def ask(system: str, user: str, schema: type[_Answer], what: str) -> _Answer:
        try:
            return llm.parse(system, user, schema, model=model, max_tokens=MAX_ANSWER_TOKENS)
        except Exception as e:
            raise TitleError(f"{what} : {e}. Aucun titre n'est proposé sans avoir été jugé.") from e

    batch = ask(
        WRITE_SYSTEM, write_prompt(script, report, settings), CandidateBatch, "Les titres n'ont pas pu être écrits"
    )
    found = Search(at=datetime.now(UTC).isoformat(timespec="seconds"), text_hash=text_hash(script))

    def refuse(candidate: Candidate, stage: Literal["filters", "reader", "author"], reason: str) -> None:
        found.refused.append(Refused(title=candidate.title, thumbnail=candidate.thumbnail, stage=stage, reason=reason))

    passed: list[tuple[int, Candidate]] = []
    for number, candidate in enumerate(batch.pairs[: settings.titles.candidates]):
        candidate.title, candidate.thumbnail = candidate.title.strip(), candidate.thumbnail.strip()
        problems = filter_problems(candidate, script, report, [c.title for _, c in passed])
        if problems:
            refuse(candidate, "filters", " ; ".join(problems))
        else:
            passed.append((number, candidate))
    if not passed:
        return found

    cold = ask(READER_SYSTEM, reader_prompt(passed), ColdBatch, "Le lecteur n'a pas pu juger")
    readings = {r.id: r for r in cold.readings}
    understood: list[tuple[int, Candidate]] = []
    for number, candidate in passed:
        reading = readings.get(number)
        problems = ["non jugée par le lecteur"] if reading is None else reader_problems(reading)
        if problems:
            refuse(candidate, "reader", " ; ".join(problems))
        else:
            understood.append((number, candidate))
    if not understood:
        return found

    user = (
        f"{write_prompt(script, report, settings).rsplit(chr(10) * 2, 1)[0]}\n\nPaires :\n{reader_prompt(understood)}"
    )
    judged = ask(AUTHOR_SYSTEM, user, VerdictBatch, "L'auteur n'a pas pu juger")
    verdicts = {v.id: v for v in judged.verdicts}
    kept: list[tuple[Candidate, Verdict]] = []
    for number, candidate in understood:
        verdict = verdicts.get(number)
        if verdict is None or not verdict.keep:
            refuse(candidate, "author", (verdict.reason if verdict else "") or "non retenue par l'auteur")
        else:
            kept.append((candidate, verdict))
    chosen = pick(kept)
    for candidate, _ in kept:
        if candidate not in chosen:
            refuse(candidate, "author", "moins bien classée qu'une paire du même angle ou que les trois retenues")
    found.finalists = [
        Pair(id=i, title=c.title, thumbnail=c.thumbnail, angle=ANGLE_LABELS[c.angle]) for i, c in enumerate(chosen)
    ]
    return found


def run_titles(run_dir: Path, settings: Settings, llm: LLMClient | None = None) -> Search:
    """Search the titles of a run and add the result to ``titles.json``; the script is never touched.

    Raises:
        TitleError: without a script, or when a call fails (nothing is saved).
    """
    try:
        script = Script.model_validate_json((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TitleError("Pas de script lisible dans cette vidéo : écrivez d'abord le script.") from e
    try:
        report: FactCheckReport | None = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        report = None
    with costs.context(run_dir, "titles"):
        found = search(script, report, settings, llm or LLMClient(settings))
    data = read_titles(run_dir)
    data.searches = [*data.searches, found][-MAX_SEARCHES:]
    data.save(run_dir)
    logger.info(f"Titres : {len(found.finalists)} paire(s) retenue(s), {len(found.refused)} écartée(s)")
    return found
