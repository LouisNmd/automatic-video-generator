"""The title engine (#425): pairs of a YouTube title and a thumbnail text, written, filtered and judged twice.

Three grouped Claude calls, never one per candidate:

1. an **author** writes pairs, each with the passage of the script it rests on;
2. a **cold reader** gets the pairs and nothing else (no script, no subject, no passage) and looks for what is
   *broken*, not for what is left unsaid (#496): a title is there to raise a question. Kept apart on purpose: a judge
   who knows the story understands everything;
3. the **author** reads the survivors again with the script and the facts: false, exaggerated, beside the point or
   giving the ending away is dropped; the rest is ranked.

Each half of a pair is judged on its own: a sound title survives a broken thumbnail text and is proposed alone. A
fault only counts when the reader quotes the words, and « not natural » also needs his rewriting; that one is a doubt,
which ranks the pair after the others, never a refusal.

Free filters run before any judge. It writes ``titles.json`` and never changes the script: the person chooses. No
score and no promise of views. A failed judge stops the search: pairs that were not judged are never shown.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core import costs
from ...core import run_state as rs
from ...core.config import Settings
from ...core.files import read_model, write_json_atomic
from ...core.hashing import sha256_json
from ...core.script_models import Script, spoken_words
from ...core.text import plain
from ..factcheck.fact_checker import FactCheckReport
from ..hook.filters import EMPTY_ANNOUNCES, LEGEND, NEAR_DUPLICATE, unsaid_details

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


Fault = Literal["none", "nonsense", "misleading", "unnatural", "orphan_number"]
#: The only faults there are. ``unnatural`` is a doubt; the three others drop the half.
FAULT_LABELS: dict[str, str] = {
    "nonsense": "les mots mis ensemble n'ont pas de sens",
    "misleading": "on comprend une autre histoire",
    "unnatural": "tournure à vérifier",
    "orphan_number": "nombre dont on ne sait pas ce qu'il compte",
}
DOUBT = "unnatural"


class ColdReading(BaseModel):
    id: int
    title_meaning: str = Field(description="Ce que tu comprends du titre seul, en une phrase.")
    title_question: str = Field(description="La question que le titre donne envie de poser. Une qualité.")
    title_fault: Fault = Field(description="Le défaut du titre, ou none. Dans le doute, none.")
    title_fault_words: str = Field(description="Les mots exacts du titre en cause, recopiés, ou vide.")
    title_rewrite: str = Field(description="Si unnatural : comment un Français dirait la même chose, sinon vide.")
    thumbnail_meaning: str = Field(description="Ce que tu comprends du texte de miniature, lu avec son titre.")
    thumbnail_question: str = Field(description="La question que la miniature donne envie de poser. Une qualité.")
    thumbnail_fault: Fault = Field(description="Le défaut de la miniature, ou none. Dans le doute, none.")
    thumbnail_fault_words: str = Field(description="Les mots exacts de la miniature en cause, recopiés, ou vide.")
    thumbnail_rewrite: str = Field(description="Si unnatural : comment un Français dirait la même chose, sinon vide.")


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
    """A proposal. One half may be empty: the other one was broken."""

    id: int
    title: str
    thumbnail: str
    angle: str = ""
    #: What the reader doubted, or why one half is missing (French).
    note: str = ""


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
    return read_model(run_dir / TITLES_FILE, TitlesFile) or TitlesFile()


def story_of(script: Script) -> list[str]:
    return [" ".join(spoken_words(scene.text)) for scene in script.scenes]


def text_hash(script: Script) -> str:
    """Of the spoken texts: the search is said to be old when they change."""
    return sha256_json(story_of(script), ensure_ascii=False, sort_keys=False, default=None)[:16]


# ------------------------------------------------------------------ free filters


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", plain(_THOUSANDS.sub("", text))) if w not in _STOPWORDS}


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
    if "doubtful" in verdicts and not any(phrase in plain(candidate.title) for phrase in LEGEND):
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
    wanted = " ".join(re.findall(r"[a-z0-9]+", plain(candidate.passage)))
    if (
        not wanted
        or not 0 <= candidate.scene < len(story)
        or f" {wanted} " not in f" {' '.join(re.findall(r'[a-z0-9]+', plain(story[candidate.scene])))} "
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
    "- Compris seul : quelqu'un qui n'a pas vu la vidéo comprend la phrase, pas forcément à quoi elle se "
    "rapporte. Aucun raccourci qui la rend incompréhensible avant la scène.\n"
    "- Le titre peut résumer le thème ou l'enjeu (un défi, une condition, une contradiction), sans nommer tous "
    "ses éléments.\n"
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
    "vidéos dont tu ne sais rien, et c'est normal : un titre donne envie de savoir, il n'explique pas. Ne lui "
    "reproche jamais ce que la vidéo expliquera : qui, quoi, lequel, pourquoi, comment, ni la fin.\n\n"
    "« Cette », « ce », « il » ou « ils » peuvent désigner quelqu'un ou quelque chose que la vidéo montrera : c'est "
    "normal. Une condition, une phrase sans verbe ou une formule courte sont permises.\n\n"
    "Pour chaque paire, lis d'abord le titre seul, puis le texte de miniature avec son titre. Dis ce que tu "
    "comprends, puis la question que tu te poses. Ne signale un défaut que si la phrase est cassée : mots qui ne "
    "vont pas ensemble (nonsense), sens trompeur (misleading), tournure que tu dirais autrement (unnatural : écris "
    "alors comment), nombre dont on ne sait pas ce qu'il compte (orphan_number). Cite les mots en cause. Dans le "
    "doute, il n'y a pas de défaut."
)

AUTHOR_SYSTEM = (
    "Tu es l'auteur de la vidéo : tu connais le récit et la vérification des faits. Parmi les paires proposées, "
    "écarte celles qui sont fausses, exagérées, portent sur un détail accessoire ou donnent la chute (même "
    "reformulée). Ne pas dire la fin est voulu, et une question que le titre laisse ouverte n'est pas un défaut. "
    "Une paire peut n'avoir qu'un titre ou qu'une miniature : juge ce qu'elle a. Note et classe celles que tu "
    "gardes. Rends un verdict pour chaque paire."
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
    return "\n\n".join(
        f"Paire {i}\nTitre : {c.title or '(aucun)'}\nMiniature : {c.thumbnail or '(aucune)'}" for i, c in pairs
    )


def _spelled(text: str) -> str:
    return f" {' '.join(re.findall(r'[a-z0-9]+', plain(text)))} "


class Finding(BaseModel):
    """A fault that holds, in French."""

    reason: str
    #: Ranks the pair after the others instead of dropping the half.
    doubt: bool = False


def _finding(text: str, fault: Fault, words: str, rewrite: str) -> Finding | None:
    """The fault of one half, ignored when it does not quote the text, or says « unnatural » without a better way."""
    quoted = _spelled(words)
    if fault == "none" or not quoted.strip() or quoted not in _spelled(text):
        return None
    reason = f"{FAULT_LABELS[fault]} (« {words.strip()} »)"
    if fault != DOUBT:
        return Finding(reason=reason)
    better = _spelled(rewrite)
    if not better.strip() or better in (_spelled(text), quoted):
        return None
    return Finding(reason=f"{reason}, on dirait plutôt « {rewrite.strip()} »", doubt=True)


def read_faults(candidate: Candidate, reading: ColdReading) -> tuple[Finding | None, Finding | None]:
    """The faults of the title and of the thumbnail text, each on its own."""
    return (
        _finding(candidate.title, reading.title_fault, reading.title_fault_words, reading.title_rewrite),
        _finding(
            candidate.thumbnail, reading.thumbnail_fault, reading.thumbnail_fault_words, reading.thumbnail_rewrite
        ),
    )


def pick(kept: list[tuple[Candidate, Verdict]], doubted: set[int] | None = None) -> list[Candidate]:
    """The best of different angles. ``doubted`` (positions in ``kept``) only fill the places left; at equal quality a
    half pair comes after a whole one, and a title a phone may cut after a short one."""

    def order(item: tuple[int, tuple[Candidate, Verdict]]) -> tuple[bool, int, bool, bool, int]:
        number, (candidate, verdict) = item
        half = not (candidate.title and candidate.thumbnail)
        return number in (doubted or set()), -verdict.quality, half, len(candidate.title) > AIMED_CHARS, verdict.rank

    chosen: list[Candidate] = []
    for _, (candidate, _verdict) in sorted(enumerate(kept), key=order):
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
    notes: dict[int, str] = {}
    doubts: set[int] = set()
    for number, candidate in passed:
        reading = readings.get(number)
        if reading is None:
            refuse(candidate, "reader", "non jugée par le lecteur")
            continue
        faults = read_faults(candidate, reading)
        said = [f"{half} : {fault.reason}" for half, fault in zip(("titre", "miniature"), faults, strict=True) if fault]
        broken = [fault is not None and not fault.doubt for fault in faults]
        if any(broken):
            refuse(candidate, "reader", " ; ".join(said))  # the whole pair stays at hand, with its reason
        if all(broken):
            continue
        if broken[0]:
            candidate = candidate.model_copy(update={"title": ""})
        if broken[1]:
            candidate = candidate.model_copy(update={"thumbnail": ""})
        if any(fault is not None and fault.doubt for fault in faults):
            doubts.add(number)
        notes[number] = " ; ".join(said)
        understood.append((number, candidate))
    if not understood:
        return found

    user = (
        f"{write_prompt(script, report, settings).rsplit(chr(10) * 2, 1)[0]}\n\nPaires :\n{reader_prompt(understood)}"
    )
    judged = ask(AUTHOR_SYSTEM, user, VerdictBatch, "L'auteur n'a pas pu juger")
    verdicts = {v.id: v for v in judged.verdicts}
    kept: list[tuple[Candidate, Verdict]] = []
    numbers: list[int] = []
    for number, candidate in understood:
        verdict = verdicts.get(number)
        if verdict is None or not verdict.keep:
            refuse(candidate, "author", (verdict.reason if verdict else "") or "non retenue par l'auteur")
        else:
            kept.append((candidate, verdict))
            numbers.append(number)
    chosen = pick(kept, {i for i, number in enumerate(numbers) if number in doubts})
    for candidate, _ in kept:
        if candidate not in chosen:
            refuse(candidate, "author", "moins bien classée qu'une paire du même angle ou que les trois retenues")
    of = {id(candidate): number for (candidate, _), number in zip(kept, numbers, strict=True)}
    found.finalists = [
        Pair(id=i, title=c.title, thumbnail=c.thumbnail, angle=ANGLE_LABELS[c.angle], note=notes[of[id(c)]])
        for i, c in enumerate(chosen)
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
