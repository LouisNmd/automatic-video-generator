"""The hook engine (#188): candidates, free filters, a « viewer » judge, an « author » check and a ranking.

Today one hook is written in the same call as the whole script. The reading of #109 finds a hook that is *wrong*
(no question, unclear without sound, inexact); nothing finds one that is *correct but bland*. This module writes many
candidates from the facts that the fact-check confirmed, filters them with code (free), asks a judge who sees only
the sentence and the image what he understands and wonders, checks them against the real story, and ranks the
survivors two by two, in both orders.

It writes ``hook.json`` and **never changes the script**: any failure leaves the script as it is, with a warning.
The current hook of the script competes like any other candidate and may win. No score and no audience forecast:
this judge sorts, it does not predict.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from . import costs
from . import run_state as rs
from .config import Settings
from .fact_checker import ClaimCheck, FactCheckReport
from .llm import LLMClient
from .motion_writer import write_json_atomic
from .script_models import Scene, Script, Shot, Staging, hook_sentence, spoken_words, staging_problems
from .script_style import capitalised, numbers_in
from .staging import candidates as recipe_candidates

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

#: Candidates that must be of the priority family, and direct questions among them (form, whatever the family):
#: mostly questions (#370). ``MIN_QUESTIONS`` is out of ``QUESTIONS_OUT_OF`` candidates, scaled to the setting.
MIN_DEFIES_SENSE = 2
MIN_QUESTIONS = 9
QUESTIONS_OUT_OF = 12
#: Questions among the finalists, when enough of them survive.
FINALIST_QUESTIONS = 2
MIN_FAMILIES = 5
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
GREETINGS = re.compile(r"\b(bonjour|salut|bonsoir|coucou|hello|bienvenue)\b", re.IGNORECASE)
EMPTY_ANNOUNCES = re.compile(
    r"va vous surprendre|vous allez (?:être |etre )?(?:surpris|choqué|choque|stupéfait)|"
    r"vous n['’]allez pas (?:le |y )?croire|vous ne devinerez (?:jamais|pas)|"
    r"incroyable mais vrai|ce qui s['’]est passé ensuite|aujourd['’]hui,? (?:on|nous|je)|"
    r"je vais vous (?:raconter|expliquer|parler)|on va (?:voir|parler|découvrir)",
    re.IGNORECASE,
)
#: A turn of the character inside the shot: front **and** profile in the same plan is not drawn by the 2D engine.
TURNS = re.compile(r"\bturn(?:s|ed|ing)?\b[^.]*\b(?:around|camera|front|profile|towards? us|toward the viewer)", re.I)


class HookError(RuntimeError):
    """The engine cannot run (no fact-check yet, no usable answer): French message, the script is untouched."""


# ------------------------------------------------------------------ what the model writes and answers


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
    facing: Literal["front", "profile"] = Field(
        description="Le personnage est de face ou de profil pendant TOUT le plan, jamais l'un puis l'autre."
    )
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
    candidates: list[Candidate]


class ViewerReading(BaseModel):
    """What a viewer who has only the sentence and the image understands and wonders."""

    who: str = Field(description="Qui est dans la phrase ? Une courte description.")
    unidentified_people: int = Field(
        description="Nombre de personnes ou de groupes de la phrase que tu es incapable d'identifier (« il », « ils »)."
    )
    question: str = Field(description="La question que tu te poses. Vide si aucune.")
    ordinary_explanations: list[str] = Field(description="Trois explications ordinaires, même banales.")
    explanations_effortless: bool = Field(
        description="true si ces trois explications t'ont été trouvées sans effort : le mystère est trop vague."
    )
    imagined_ending: str = Field(description="La fin que tu imagines, en une phrase.")
    guess_from_image_alone: str = Field(description="Ce que tu devines avec l'image SEULE, sans la phrase.")
    humor: bool = Field(description="true s'il y a de l'humour dans la phrase ou l'image.")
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


class AuthorCheck(BaseModel):
    """The author, who knows the story, checks the candidate against it."""

    ending_matches_payoff: bool = Field(description="true si la fin imaginée par le spectateur est la vraie chute.")
    image_gives_payoff: bool = Field(description="true si ce que l'image seule fait deviner est la vraie chute.")
    shows_cause: bool = Field(
        description="true si la phrase ou l'image montre la CAUSE de l'acte, alors que c'est la question ouverte."
    )
    gives_result_and_means: bool = Field(
        description=(
            "true si la phrase donne à la fois le résultat ET le moyen (« il mesure la Terre » laisse le comment "
            "ouvert ; y ajouter le moyen le referme)."
        )
    )
    false_alone: bool = Field(
        description="true si quelqu'un qui ne verrait que l'accroche croirait quelque chose de faux."
    )
    answered_in_story: bool = Field(description="true si le récit actuel contient la réponse à la question ouverte.")
    answered_with_edits: bool = Field(
        description="true si le récit contient la réponse une fois les retouches proposées appliquées."
    )
    closes_link: bool = Field(
        default=False,
        description="true si la phrase dit COMMENT le moyen produit le résultat : il n'y a plus rien à découvrir.",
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
    stays: Literal["A", "B"] = Field(description="Laquelle te fait rester ?")
    reason: str = Field(default="", description="En une phrase.")


# ------------------------------------------------------------------ what hook.json holds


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
    stage: Literal["filters", "viewer", "author", "ranking"] = "filters"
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
    #: How many candidates each reason refused: to watch the new rules, never to block.
    refusal_counts: dict[str, int] = Field(default_factory=dict)
    reason: str = ""
    warnings: list[str] = Field(default_factory=list)

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / rs.HOOK, self.model_dump())

    @classmethod
    def load(cls, run_dir: Path) -> HookResult | None:
        try:
            return cls.model_validate_json((run_dir / rs.HOOK).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


# ------------------------------------------------------------------ helpers


def _plain(text: str) -> str:
    """Lower case, no accent, no curly apostrophe: for comparing sentences and finding set phrases."""
    text = text.replace("’", "'").lower()
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _plain(text)))


def _digest(data: object) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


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
    wanted = _plain(claim).strip()
    if not wanted:
        return None
    for check in report.checks:
        have = _plain(check.claim).strip()
        if check.scene == scene and (have == wanted or have in wanted or wanted in have):
            return check
    return None


# ------------------------------------------------------------------ filters (code, free)


def filter_problems(
    entry: HookEntry, report: FactCheckReport, settings: Settings, earlier: list[HookEntry]
) -> list[str]:
    """Why a candidate is refused before any judge is paid: French reasons, empty when it passes."""
    problems: list[str] = []
    words = len(spoken_words(entry.text))
    limit = settings.project.max_hook_words
    if words > limit:
        problems.append(f"{words} mots, maximum {limit}")
    if not entry.text.strip():
        problems.append("phrase vide")
    if re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", entry.text):
        problems.append("contient une année")
    if GREETINGS.search(entry.text):
        problems.append("salutation")
    if EMPTY_ANNOUNCES.search(entry.text):
        problems.append("annonce vide (« va vous surprendre »…)")
    problems += _claim_problems(entry, report)
    scene = Scene(text=entry.text, beat="hook", shot=entry.shot, claims=[entry.claim], staging=entry.staging)
    problems += [p.replace("scène 1 : ", "") for p in staging_problems(0, scene)]
    if entry.staging.subject == "object" or not recipe_candidates(entry.staging):  # a hook shows someone
        problems.append("aucun plan type possible pour cette mise en scène")
    if TURNS.search(entry.shot.motion):
        problems.append("le personnage se tourne dans le plan (de face puis de profil) : le moteur 2D ne le gère pas")
    words_here = _words(entry.text)
    for other in earlier:
        shared = len(words_here & _words(other.text)) / max(1, min(len(words_here), len(_words(other.text))))
        if other.status != "refused" and shared >= NEAR_DUPLICATE:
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
            said = _plain(entry.text)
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
    wanted = " ".join(re.findall(r"[a-z0-9]+", _plain(evidence.passage))) if evidence else ""
    if evidence is None or not wanted or not 0 <= evidence.scene < len(story):
        problems.append("aucun passage du script à l'appui")
    elif f" {wanted} " not in f" {' '.join(re.findall(r'[a-z0-9]+', _plain(story[evidence.scene])))} ":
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


# ------------------------------------------------------------------ prompts

CANDIDATES_SYSTEM = (
    "Tu écris des accroches pour une vidéo verticale de 35 à 50 secondes sur un fait historique, racontée en "
    "français. L'accroche est la première phrase, lue sur la première image. Le spectateur décide de rester en "
    "quelques secondes, souvent sans le son.\n\n"
    "Tu reçois : le récit, la liste des affirmations vérifiées et le nombre de candidates. Le récit est ta SEULE "
    "matière : chaque nom, nombre, lieu, geste et objet de l'accroche est dit par la voix dans au moins une scène, que "
    "tu cites dans `script_evidence` (scène et passage recopié). La liste des affirmations sert seulement à écarter ce "
    "qui n'est pas sûr. Une affirmation « douteuse » ne se dit que si la phrase dit elle-même « selon la légende » ou "
    "l'équivalent. Les affirmations fausses ou non vérifiées sont interdites.\n\n"
    "Règles :\n"
    "- Une seule phrase, {max_words} mots au plus, sans année, sans salutation, sans annonce vide (« va vous "
    "surprendre »).\n"
    "- Famille prioritaire `defies_sense` : un personnage fait quelque chose qui défie le bon sens, sans que l'on "
    "sache pourquoi ni comment. Au moins {min_defies} candidates de cette famille.\n"
    "- Fais passer l'enjeu : l'intention d'un geste, la tension d'une expérience, l'écart entre ce qu'on voit et ce "
    "qu'on en conclut. Pars d'un geste ou d'un objet précis du récit.\n"
    "- Jamais de question de cours (définition, origine, culture générale : « qu'est-ce que… ? », « d'où vient… ? », "
    "« à quoi sert… ? »).\n"
    "- Un contraste net entre deux éléments concrets du récit (le moyen et le résultat) est bienvenu dans une "
    "question, tant que le lien entre eux reste à découvrir ; dans une affirmation, il est refusé.\n"
    "- Une phrase fluide, naturelle à voix haute : sujet et verbe proches, pas de relatives enchaînées, pas de jargon, "
    "pas de familiarité gratuite. Varie les formes de question. Une question ne suppose rien de faux.\n"
    "- Les retouches (`edits`) ne servent qu'aux raccords (la scène 2, la chute) : elles n'ajoutent aucun fait.\n"
    "- Au moins {min_questions} candidates sont des questions directes (`form: question`), quelle que soit la famille.\n"  # noqa: E501
    "- Au moins {min_families} familles différentes parmi : defies_sense, strange_gesture, impossible_figure, "
    "contradiction, effect_before_cause, imminent_danger, mysterious_object, hidden_intent.\n"
    "- Une personne ou un groupe que l'on peut identifier. Pas d'humour. Pas de formule récurrente d'une candidate à "
    "l'autre. Un nom célèbre est permis s'il a un sens pour le spectateur.\n"
    "- Aucune omission trompeuse : quelqu'un qui ne verrait que l'accroche ne doit rien croire de faux.\n"
    "- Ne donne ni la cause ni le dénouement, et dans une affirmation jamais à la fois le résultat et le moyen. "
    "Ouvrir sur l'image du retournement est permis, sans donner l'issue.\n"
    "- Chaque candidate est une seule scène : donne le plan (`shot`) et la mise en scène (`staging`) de la scène 0, "
    "le personnage de face OU de profil pendant tout le plan (`facing`), le bruit lié à l'action, la question ouverte, "
    "le numéro de la scène du récit qui y répond, et les retouches que le récit demanderait (scène, avant, après, "
    "indispensable ou non).\n"
    "- Le mot déclencheur du `staging` est un mot de la phrase, recopié exactement.\n"
    "Écris exactement {count} candidates."
)

VIEWER_SYSTEM = (
    "Tu fais défiler des vidéos sur ton téléphone. Tu vois une image et tu lis une phrase, rien d'autre : tu ne "
    "connais ni le sujet, ni le titre, ni la suite. Réponds honnêtement, comme un spectateur curieux et pressé. "
    "Qui est dans la phrase ? Combien de personnes ou de groupes ne sais-tu pas identifier ? Quelle question te "
    "poses-tu ? Donne trois explications ordinaires ; dis si elles te sont venues sans effort. Quelle fin imagines-tu ? "  # noqa: E501
    "Que devines-tu avec l'image seule ? Y a-t-il de l'humour ? Un nom de pays actuel désigne-t-il ici un territoire "
    "ancien ? Est-ce une question de cours ? La phrase est-elle lourde à dire à voix haute, et sur quel mot ?"
)

AUTHOR_SYSTEM = (
    "Tu es l'auteur de cette vidéo : tu connais le récit et la vérification des faits. Un spectateur qui n'a vu que "
    "l'accroche et l'image décrit ce qu'il comprend et imagine. Compare avec le récit et réponds oui ou non à chaque "
    "question : sa fin imaginée est-elle la vraie chute ? Ce qu'il devine avec l'image seule est-il la vraie chute ? La "  # noqa: E501
    "phrase ou l'image montre-t-elle la cause de l'acte, alors que c'est la question ouverte ? La phrase donne-t-elle "
    "à la fois le résultat et le moyen (« il mesure la Terre » laisse le comment ouvert ; y ajouter le moyen le "
    "referme) ? Quelqu'un qui ne verrait que l'accroche croirait-il quelque chose de faux ? Le récit contient-il la "
    "réponse à la question ouverte, avec et sans les retouches proposées ? Une question qui oppose le moyen et le "
    "résultat ne montre pas la cause tant qu'elle ne dit pas comment l'un produit l'autre. Une question qui suppose "
    "quelque chose de faux fait croire du faux. L'accroche cite-t-elle un détail qu'aucune scène ne dit ? Une "
    "retouche ajoute-t-elle un fait ? Tu juges l'accroche, pas le récit."
)

PAIR_SYSTEM = (
    "Tu fais défiler des vidéos. Deux accroches (phrase + image) te sont proposées, A et B. Tu ne connais ni le sujet "
    "ni la suite. Laquelle te fait rester ? À envie égale, choisis la phrase la plus naturelle à dire. Réponds A ou B, "
    "même si la différence est mince."
)


def min_questions(candidates: int) -> int:
    return max(1, round(candidates * MIN_QUESTIONS / QUESTIONS_OUT_OF))


def candidates_prompt(script: Script, material: list[MaterialItem], settings: Settings) -> tuple[str, str]:
    system = CANDIDATES_SYSTEM.format(
        max_words=settings.project.max_hook_words,
        min_defies=MIN_DEFIES_SENSE,
        min_questions=min_questions(settings.hook.candidates),
        min_families=MIN_FAMILIES,
        count=settings.hook.candidates,
    )
    story = "\n".join(f"Scène {i} : {' '.join(spoken_words(s.text))}" for i, s in enumerate(script.scenes))
    facts = "\n".join(f"- scène {m.scene} [{m.verdict}] {m.claim}" for m in material)
    cast = ", ".join(f"{c.id} ({c.name})" for c in script.cast) if script.cast else "aucun"
    user = (
        f"Récit (voix) :\n{story}\n\nPersonnages (cast) : {cast}\n\nAffirmations vérifiées :\n{facts}\n\n"
        f"Écris {settings.hook.candidates} candidates."
    )
    return system, user


# ------------------------------------------------------------------ the engine


class HookEngine:
    """Writes, filters, judges and ranks the hooks of a run. Every model call goes through ``llm`` (fakeable)."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    @property
    def model(self) -> str:
        return self.settings.hook.model

    # -- steps -----------------------------------------------------------------

    def write_candidates(self, script: Script, material: list[MaterialItem]) -> list[Candidate]:
        system, user = candidates_prompt(script, material, self.settings)
        try:
            batch = self.llm.parse(system, user, CandidateBatch, model=self.model)
        except Exception as e:
            raise HookError(f"Les accroches n'ont pas pu être écrites : {e}") from e
        return batch.candidates

    def read_as_viewer(self, entry: HookEntry) -> ViewerReading:
        """The judge gets the sentence and the image, **never** the script, the title, the subject or the family."""
        user = f"Phrase : « {entry.text} »\n\n{describe(entry.shot, entry.sound)}"
        return self.llm.parse(VIEWER_SYSTEM, user, ViewerReading, model=self.model)

    def check_as_author(self, entry: HookEntry, script: Script, report: FactCheckReport) -> AuthorCheck:
        story = "\n".join(f"Scène {i} : {' '.join(spoken_words(s.text))}" for i, s in enumerate(script.scenes))
        facts = "\n".join(f"- scène {c.scene} [{c.verdict}] {c.claim}" for c in report.checks)
        edits = "\n".join(f"- scène {e.scene} : « {e.before} » → « {e.after} »" for e in entry.edits) or "aucune"
        viewer = entry.viewer
        user = (
            f"Titre : {script.title}\n\nRécit :\n{story}\n\nVérification des faits :\n{facts}\n\n"
            f"Accroche : « {entry.text} »\n{describe(entry.shot, entry.sound)}\n"
            f"Question ouverte visée : {entry.open_question}\n"
            f"Scène qui y répond : {entry.answered_in_scene}\nRetouches proposées :\n{edits}\n\n"
            f"Ce que comprend le spectateur : fin imaginée « {viewer.imagined_ending if viewer else ''} » ; "
            f"avec l'image seule il devine « {viewer.guess_from_image_alone if viewer else ''} »."
        )
        return self.llm.parse(AUTHOR_SYSTEM, user, AuthorCheck, model=self.model)

    def compare(self, a: HookEntry, b: HookEntry) -> str:
        user = (
            f"Accroche A : « {a.text} »\n{describe(a.shot, a.sound)}\n\n"
            f"Accroche B : « {b.text} »\n{describe(b.shot, b.sound)}"
        )
        return self.llm.parse(PAIR_SYSTEM, user, PairChoice, model=self.model).stays

    # -- the whole run ----------------------------------------------------------

    def run(self, script_raw: dict[str, Any], report: FactCheckReport) -> HookResult:
        script = Script.model_validate(script_raw)
        if not script.scenes:
            raise HookError("Le script n'a aucune scène.")
        result = HookResult(
            script_hash=_digest(script_raw),
            factcheck_hash=_digest(report.model_dump(mode="json")),
            max_hook_words=self.settings.project.max_hook_words,
            material=material_of(report),
        )
        if not result.material:
            raise HookError(
                "Aucune affirmation confirmée dans la vérification des faits : rien d'où partir pour une accroche."
            )
        entries = self._entries(script, self.write_candidates(script, result.material))
        result.entries = entries
        self._filter(entries, report, spoken_story(script))
        self._judge_as_viewer(entries, result)
        self._check_as_author(entries, script, report, result)
        self._rank(entries, result)
        result.finalists = [e.id for e in entries if e.status == "finalist"]
        for entry in entries:
            for reason in entry.reasons:
                result.refusal_counts[reason] = result.refusal_counts.get(reason, 0) + 1
        if not result.finalists:
            result.weak_subject = True
            result.reason = self._weak_reason(entries)
        return result

    # -- details -----------------------------------------------------------------

    def _entries(self, script: Script, written: list[Candidate]) -> list[HookEntry]:
        first = script.scenes[0]
        current_staging = first.staging or _fallback_staging(first.text)
        entries = [
            HookEntry(
                id=0,
                source="current",
                text=hook_text(script),
                family="current",
                form="question" if hook_text(script).endswith("?") else "statement",
                claim=first.claims[0] if first.claims else "",
                shot=first.shot,
                staging=current_staging,
            )
        ]
        for n, c in enumerate(written, start=1):
            entries.append(
                HookEntry(
                    id=n,
                    text=c.text.strip(),
                    family=c.family,
                    form=c.form,
                    claim_scene=c.claim_scene,
                    claim=c.claim,
                    script_evidence=c.script_evidence,
                    shot=c.shot,
                    staging=c.staging,
                    sound=c.sound,
                    image_fr=c.image_fr,
                    sound_fr=c.sound_fr,
                    open_question=c.open_question,
                    answered_in_scene=c.answered_in_scene,
                    edits=c.edits,
                )
            )
        return entries

    @staticmethod
    def _refuse(entry: HookEntry, stage: Literal["filters", "viewer", "author", "ranking"], reasons: list[str]) -> None:
        entry.status = "refused"
        entry.stage = stage
        entry.reasons = reasons

    def _filter(self, entries: list[HookEntry], report: FactCheckReport, story: list[str]) -> None:
        for entry in entries:
            problems = filter_problems(entry, report, self.settings, [e for e in entries if e.id < entry.id])
            problems += fidelity_problems(entry, story)
            added = [edit for edit in entry.edits if unsaid_details(edit.after, story)]
            if any(edit.essential for edit in added):
                problems.append("une retouche indispensable ajoute un fait que le script ne dit pas")
            entry.edits = [edit for edit in entry.edits if edit not in added]
            if problems:
                self._refuse(entry, "filters", problems)

    def _alive(self, entries: list[HookEntry]) -> list[HookEntry]:
        return [e for e in entries if e.status != "refused"]

    def _judge_as_viewer(self, entries: list[HookEntry], result: HookResult) -> None:
        for entry in self._alive(entries):
            try:
                entry.viewer = self.read_as_viewer(entry)
            except Exception as e:
                self._refuse(entry, "viewer", [f"le juge n'a pas pu répondre : {e}"])
                result.warnings.append(f"candidate {entry.id + 1} : réponse du juge inutilisable")
                continue
            problems = viewer_problems(entry.viewer)
            if problems:
                self._refuse(entry, "viewer", problems)

    def _check_as_author(
        self, entries: list[HookEntry], script: Script, report: FactCheckReport, result: HookResult
    ) -> None:
        alive = self._alive(entries)
        for entry in alive[MAX_AUTHOR_CHECKS:]:
            self._refuse(entry, "author", ["non contrôlée : trop de candidates restantes (économie d'appels)"])
        for entry in alive[:MAX_AUTHOR_CHECKS]:
            try:
                entry.author = self.check_as_author(entry, script, report)
            except Exception as e:
                self._refuse(entry, "author", [f"le contrôle n'a pas pu répondre : {e}"])
                result.warnings.append(f"candidate {entry.id + 1} : réponse du contrôle inutilisable")
                continue
            problems = author_problems(entry.author, entry.form)
            if problems:
                self._refuse(entry, "author", problems)

    def _rank(self, entries: list[HookEntry], result: HookResult) -> None:
        pool = ranking_pool(self._alive(entries))
        for entry in self._alive(entries):
            if entry not in pool:
                self._refuse(entry, "ranking", ["non classée : trop de candidates restantes (économie d'appels)"])
        points = {e.id: 0 for e in pool}
        for i, a in enumerate(pool):
            for b in pool[i + 1 :]:
                for first, second in ((a, b), (b, a)):  # both orders: the position of a sentence must not decide
                    try:
                        winner = first if self.compare(first, second) == "A" else second
                        points[winner.id] += 2
                    except Exception as e:
                        points[first.id] += 1
                        points[second.id] += 1
                        result.warnings.append(f"comparaison {a.id + 1}/{b.id + 1} : réponse inutilisable ({e})")
        ordered = sorted(pool, key=lambda e: (-points[e.id], e.id))
        for entry in pool:
            entry.points = points[entry.id]
        for entry, rank in zip(pick_finalists(ordered), range(1, FINALISTS + 1), strict=False):
            entry.status = "finalist"
            entry.rank = rank

    @staticmethod
    def _weak_reason(entries: list[HookEntry]) -> str:
        counts: dict[str, int] = {}
        for entry in entries:
            for reason in entry.reasons[:1]:
                counts[reason] = counts.get(reason, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        causes = " ; ".join(f"{reason} ({n})" for reason, n in top)
        return f"Aucune accroche ne passe les filtres et les juges. Principaux refus : {causes}."


def _fallback_staging(text: str) -> Staging:
    """A script written before the 2D engine has no description: the current hook then fails the staging filter."""
    word = (spoken_words(text) or [""])[0]
    return Staging(
        subject="character", action="none", framing="medium", trigger=word, decor="", decor_id="", object="", target=""
    )


def viewer_problems(reading: ViewerReading) -> list[str]:
    """What the code decides from the viewer's answers."""
    problems: list[str] = []
    if reading.unidentified_people > 1:
        problems.append("plus d'une personne impossible à identifier (« il » et « ils »)")
    if not reading.question.strip():
        problems.append("aucune question ne se pose")
    if reading.explanations_effortless:
        problems.append("trois explications ordinaires trouvées sans effort : trop vague")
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


def author_problems(check: AuthorCheck, form: str = "statement") -> list[str]:
    """What the code decides from the author's answers (the story is the reference)."""
    problems: list[str] = []
    if check.ending_matches_payoff:
        problems.append("la fin imaginée par le spectateur est la vraie chute")
    if check.image_gives_payoff:
        problems.append("l'image seule laisse deviner la chute")
    if check.shows_cause:
        problems.append("la phrase ou l'image montre la cause : c'est la question ouverte")
    if form == "question" and check.closes_link:
        problems.append("la question dit comment le moyen produit le résultat : rien à découvrir")
    elif form != "question" and check.gives_result_and_means:
        problems.append("la phrase donne à la fois le résultat et le moyen")
    if check.adds_detail:
        problems.append("cite un détail qu'aucune scène ne dit")
    if check.edits_add_fact:
        problems.append("une retouche ajoute un fait que le script ne dit pas")
    if check.false_alone:
        problems.append("vue seule, l'accroche fait croire quelque chose de faux")
    if not check.answered_in_story and not check.answered_with_edits:
        problems.append("le récit ne répond pas à la question, et aucune retouche ne l'ajoute")
    if problems and check.note.strip():
        problems.append(check.note.strip())
    return problems


def ranking_pool(alive: list[HookEntry]) -> list[HookEntry]:
    """At most ``MAX_RANKED`` survivors, families taken in turn so that the ranking is not one family: stable order."""
    if len(alive) <= MAX_RANKED:
        return list(alive)
    by_family: dict[str, list[HookEntry]] = {}
    for entry in alive:
        by_family.setdefault(entry.family, []).append(entry)
    pool: list[HookEntry] = []
    while len(pool) < MAX_RANKED:
        for family in list(by_family):
            if by_family[family] and len(pool) < MAX_RANKED:
                pool.append(by_family[family].pop(0))
    return sorted(pool, key=lambda e: e.id)


def pick_finalists(ordered: list[HookEntry]) -> list[HookEntry]:
    """The best ``FINALISTS``, of different families when possible, then ``FINALIST_QUESTIONS`` questions if ranked."""
    chosen: list[HookEntry] = []
    for entry in ordered:
        if len(chosen) < FINALISTS and entry.family not in {c.family for c in chosen}:
            chosen.append(entry)
    for entry in ordered:
        if len(chosen) < FINALISTS and entry not in chosen:
            chosen.append(entry)
    for question in [e for e in ordered if e.form == "question" and e not in chosen]:
        others = [e for e in chosen if e.form != "question"]
        if len(chosen) - len(others) >= FINALIST_QUESTIONS or not others:
            break
        chosen[chosen.index(max(others, key=ordered.index))] = question
    return sorted(chosen, key=ordered.index)


# ------------------------------------------------------------------ files


HISTORY = "hook_history.json"
#: How many earlier searches stay consultable (the finalists only: the refused ones are in no one's way).
MAX_HISTORY = 5


def keep_previous(run_dir: Path) -> None:
    """Before a new search overwrites ``hook.json``: keep its finalists to look at them again (#190)."""
    previous = HookResult.load(run_dir)
    if previous is None:
        return
    kept = [e for e in previous.entries if e.id in previous.finalists]
    try:
        history = json.loads((run_dir / HISTORY).read_text(encoding="utf-8"))
        history = history if isinstance(history, list) else []
    except (OSError, ValueError):
        history = []
    history.append([e.model_dump() for e in kept])
    write_json_atomic(run_dir / HISTORY, history[-MAX_HISTORY:])


def read_history(run_dir: Path) -> list[list[HookEntry]]:
    """The finalists of the earlier searches, oldest first (empty when there was none or the file is unreadable)."""
    try:
        raw = json.loads((run_dir / HISTORY).read_text(encoding="utf-8"))
        return [[HookEntry.model_validate(e) for e in group] for group in raw]
    except (OSError, ValueError, TypeError):
        return []


def run_hook(run_dir: Path, settings: Settings, llm: LLMClient | None = None) -> HookResult:
    """Read ``script.json`` and ``factcheck.json`` of a run, find the hooks and write ``hook.json``.

    Raises:
        HookError: without a script or a fact-check, or when the candidates cannot be written. The script is never
            touched, whatever happens.
    """
    try:
        script_raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise HookError("Pas de script lisible dans cette vidéo : écrivez d'abord le script.") from e
    try:
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError) as e:
        raise HookError(
            "Pas de vérification des faits dans cette vidéo : l'accroche ne part que d'affirmations confirmées. "
            "Lancez d'abord la vérification."
        ) from e
    with costs.context(run_dir, "hook"):
        result = HookEngine(settings, llm).run(script_raw, report)
    keep_previous(run_dir)
    result.save(run_dir)
    logger.info(
        f"Accroche : {len(result.finalists)} finaliste(s) sur {len(result.entries)} candidates"
        + (" — sujet faible" if result.weak_subject else "")
    )
    return result


ProgressCallback = Callable[[str], None]
