"""What is decided about a candidate by code alone: the free filters and the reading of the judges' answers."""

from __future__ import annotations

import re

from ...core.config import Settings
from ...core.hashing import sha256_json
from ...core.script_models import Scene, Script, Shot, Staging, hook_sentence, hook_word_count, spoken_words
from ...core.script_rules import staging_problems
from ...core.text import plain
from ..factcheck.fact_checker import ClaimCheck, FactCheckReport
from ..script.script_style import capitalised, numbers_in
from .models import (
    AuthorCheck,
    HookEntry,
    MaterialItem,
    ViewerReading,
)

#: Cost guards: at most this many survivors go through the (long) author check, and into the pairwise ranking.
MAX_AUTHOR_CHECKS = 8


MAX_RANKED = 6


FINALISTS = 3


#: A candidate that shares this part of its words with a better placed one is the same sentence.
NEAR_DUPLICATE = 0.7


#: Verdicts of the fact-check that an accroche may rest on (``doubtful``: only said as a legend).
LEGEND = (
    "selon la legende",
    "d'apres la legende",
    "dit-on",
    "selon la tradition",
    "a ce qu'on raconte",
    "parait-il",
    "selon certains",
    "on raconte que",
    "d'apres la tradition",
)


_MONTHS = "janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre"


#: A full date, or a year that opens the sentence; a year elsewhere may be the surprise itself (#442). On ``_plain``.
FULL_DATE = re.compile(rf"\b(?:1er|\d{{1,2}}) (?:{_MONTHS}) (?:1\d{{3}}|20\d{{2}})\b")


LEADING_YEAR = re.compile(r"^\W*(?:(?:en|l'an|l'annee) (?:1\d{3}|20\d{2})\b|(?:1\d{3}|20\d{2}) ?[,:])")


GREETINGS = re.compile(r"\b(bonjour|salut|bonsoir|coucou|hello|bienvenue)\b", re.IGNORECASE)


EMPTY_ANNOUNCES = re.compile(
    r"va vous surprendre|vous allez (?:être |etre )?(?:surpris|choqué|choque|stupéfait)|"
    r"vous n['’]allez pas (?:le |y )?croire|vous ne devinerez (?:jamais|pas)|"
    r"incroyable mais vrai|ce qui s['’]est passé ensuite|aujourd['’]hui,? (?:on|nous|je)|"
    r"je vais vous (?:raconter|expliquer|parler)|on va (?:voir|parler|découvrir)",
    re.IGNORECASE,
)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", plain(text)))


def text_digest(data: object) -> str:
    return sha256_json(data, ensure_ascii=False, sort_keys=True, default=None)


def hook_text(script: Script) -> str:
    """The current hook: the first sentence of scene 0, with its closing mark."""
    return hook_sentence(" ".join(spoken_words(script.scenes[0].text))).sentence


def describe(entry_shot: Shot, sound: str) -> str:
    """What the viewer sees and hears: the image, never the script (the judge does not get anything else)."""
    lines = [f"Image de départ : {entry_shot.frame}", f"Ce qui se passe : {entry_shot.motion}"]
    if sound.strip():
        lines.append(f"Bruit : {sound}")
    return "\n".join(lines)


def material_of(report: FactCheckReport) -> list[MaterialItem]:
    """The claims an accroche may start from: confirmed ones, and doubtful ones (only said as a legend)."""
    return [
        MaterialItem(scene=c.scene, claim=c.claim, verdict=c.verdict, explanation=c.explanation)
        for c in report.checks
        if c.verdict in ("confirmed", "doubtful")
    ]


def _find_claim(report: FactCheckReport, scene: int, claim: str) -> ClaimCheck | None:
    wanted = plain(claim).strip()
    if not wanted:
        return None
    for check in report.checks:
        have = plain(check.claim).strip()
        if check.scene == scene and (have == wanted or have in wanted or wanted in have):
            return check
    return None


def text_problems(text: str, settings: Settings) -> list[str]:
    """What the sentence alone is refused for, whatever the story: French reasons, empty when it passes."""
    problems: list[str] = []
    words = hook_word_count(text)
    limit = settings.project.max_hook_words
    if words > limit:
        problems.append(f"{words} mots, maximum {limit}")
    if not text.strip():
        problems.append("phrase vide")
    bare = plain(text)
    if FULL_DATE.search(bare) or LEADING_YEAR.search(bare):
        problems.append("contient une date complète ou commence par une année")
    if GREETINGS.search(text):
        problems.append("salutation")
    if EMPTY_ANNOUNCES.search(text):
        problems.append("annonce vide (« va vous surprendre »…)")
    return problems


def near_duplicate(a: str, b: str) -> bool:
    """The two sentences share so many words that they are the same one."""
    first, second = _words(a), _words(b)
    return len(first & second) / max(1, min(len(first), len(second))) >= NEAR_DUPLICATE


def filter_problems(
    entry: HookEntry, report: FactCheckReport, settings: Settings, earlier: list[HookEntry]
) -> list[str]:
    """Why a candidate is refused before any judge is paid: French reasons, empty when it passes."""
    problems = text_problems(entry.text, settings)
    problems += _claim_problems(entry, report)
    scene = Scene(text=entry.text, beat="hook", shot=entry.shot, claims=[entry.claim], staging=entry.staging)
    problems += [p.replace("scène 1 : ", "") for p in staging_problems(0, scene)]
    for other in earlier:
        # Only the same words here: two close wordings are both judged, ``pick_finalists`` keeps one of them.
        if other.status != "refused" and _words(entry.text) == _words(other.text):
            problems.append(f"presque identique à la candidate {other.id + 1}")
            break
    return problems


def _claim_problems(entry: HookEntry, report: FactCheckReport) -> list[str]:
    if entry.source == "current":
        checks = [c for c in report.checks if c.scene == 0]
    else:
        found = _find_claim(report, entry.claim_scene, entry.claim)
        if found is None:
            return ["l'affirmation d'origine n'existe pas dans la vérification des faits"]
        entry.claim_verdict = found.verdict
        checks = [found]
    problems: list[str] = []
    for check in checks:
        if entry.source == "current":
            entry.claim_verdict = entry.claim_verdict or check.verdict
        if check.verdict == "confirmed":
            continue
        if check.verdict == "doubtful":
            said = plain(entry.text)
            if not any(phrase in said for phrase in LEGEND):
                problems.append("affirmation douteuse : la phrase doit dire « selon la légende » ou équivalent")
        else:
            problems.append(f"affirmation « {check.verdict} » : interdite dans une accroche")
    return problems


def fidelity_problems(entry: HookEntry, story: list[str]) -> list[str]:
    """The hook only shows what the voice says (#370): the cited passage, the numbers and the names. Free."""
    if entry.source == "current":
        return []
    problems: list[str] = []
    evidence = entry.script_evidence
    wanted = " ".join(re.findall(r"[a-z0-9]+", plain(evidence.passage))) if evidence else ""
    if evidence is None or not wanted or not 0 <= evidence.scene < len(story):
        problems.append("aucun passage du script à l'appui")
    elif f" {wanted} " not in f" {' '.join(re.findall(r'[a-z0-9]+', plain(story[evidence.scene])))} ":
        problems.append("le passage cité n'est pas dans la scène indiquée")
    unsaid = unsaid_details(entry.text, story)
    if unsaid:
        problems.append(f"absent du script : {', '.join(unsaid)}")
    return problems


def unsaid_details(text: str, story: list[str]) -> list[str]:
    """The numbers and proper nouns (capital inside a sentence) of ``text`` that no scene says."""
    said = " ".join(story)
    numbers = sorted(numbers_in(text) - numbers_in(said))
    words = _words(said)
    names = sorted({word for word, opening in capitalised(text) if not opening and not _words(word) <= words})
    return [*map(str, numbers), *names]


def spoken_story(script: Script) -> list[str]:
    return [" ".join(spoken_words(scene.text)) for scene in script.scenes]


def fallback_staging(text: str) -> Staging:
    """A script written before the 2D engine has no description: the current hook then fails the staging filter."""
    return Staging(subject="character", action="none", framing="medium", decor="", object="", target="")


def viewer_problems(reading: ViewerReading) -> list[str]:
    """What the code decides from the viewer's answers."""
    problems: list[str] = []
    if reading.unidentified_people > 1:
        problems.append("plus d'une personne impossible à identifier (« il » et « ils »)")
    if not reading.question.strip():
        problems.append("aucune question ne se pose")
    if reading.ordinary_event:
        which = reading.ordinary_event_which.strip()
        problems.append("un évènement banal donne la même phrase" + (f" : {which}" if which else ""))
    if reading.sounds_like_lesson:
        problems.append("on croit à une vidéo de sciences ou de conseils, pas à une histoire vraie")
    if reading.misleading_word:
        word = reading.misleading_word_which.strip()
        problems.append("un mot évoque autre chose" + (f" : « {word} »" if word else ""))
    if reading.unclear_link:
        problems.append("les deux parties de la phrase semblent sans rapport")
    if reading.unknown_reference:
        which = reading.unknown_reference_which.strip()
        problems.append("suppose connu ce qui ne l'est pas" + (f" : « {which} »" if which else ""))
    if reading.ordinary_answer:
        which = reading.ordinary_answer_which.strip()
        problems.append("la question appelle une réponse banale" + (f" : {which}" if which else ""))
    if reading.flat:
        problems.append("la phrase explique tout sans rien faire ressentir")
    if reading.humor:
        problems.append("de l'humour (décision : pas d'humour)")
    if reading.anachronistic_country:
        problems.append("un nom de pays actuel désigne un territoire ancien")
    if reading.school_question:
        problems.append("question de cours (définition, origine, culture générale)")
    if reading.clumsy:
        word = reading.clumsy_word.strip()
        problems.append("phrase peu naturelle" + (f" : « {word} »" if word else ""))
    return problems


def author_problems(check: AuthorCheck, question: bool = True) -> list[str]:
    """What the code decides from the author's answers (the story is the reference).

    Two rules were replayed on real answers to Louis's sentences (#442). ``image_gives_payoff`` no longer refuses: the
    outcome may be told or seen, only the explanation may not. A missing answer or an unkept promise only
    refuses a ``question``: a statement promises none.
    """
    problems: list[str] = []
    if check.explanation_given:
        problems.append("la phrase donne le comment, le pourquoi ou la ruse : rien à découvrir")
    if check.shows_cause:
        problems.append("la phrase ou l'image montre la cause : c'est la question ouverte")
    if check.weaker_fact:
        which = check.weaker_fact_which.strip()
        problems.append("un fait bien plus surprenant existe" + (f" : {which}" if which else ""))
    if check.side_subject:
        problems.append("porte sur un point secondaire de la vidéo")
    if question and check.unkept_promise:
        problems.append("annonce une explication que le récit ne donne pas")
    if check.misleading_time:
        problems.append("trompe sur la durée ou l'enchaînement des évènements")
    if check.adds_detail:
        problems.append("cite un détail qu'aucune scène ne dit")
    if check.edits_add_fact:
        problems.append("une retouche ajoute un fait que le script ne dit pas")
    if check.false_alone:
        problems.append("vue seule, l'accroche fait croire quelque chose de faux")
    if question and not check.answered_in_story and not check.answered_with_edits:
        problems.append("le récit ne répond pas à la question, et aucune retouche ne l'ajoute")
    if problems and check.note.strip():
        problems.append(check.note.strip())
    return problems


def ranking_pool(alive: list[HookEntry]) -> list[HookEntry]:
    """At most ``MAX_RANKED`` survivors, in the order they were written."""
    return alive[:MAX_RANKED]


def pick_finalists(ordered: list[HookEntry]) -> list[HookEntry]:
    """The best ``FINALISTS``, without two nearly identical sentences: no quota of family or form (#442)."""
    chosen: list[HookEntry] = []
    for entry in ordered:
        if len(chosen) < FINALISTS and not any(near_duplicate(entry.text, c.text) for c in chosen):
            chosen.append(entry)
    return chosen
