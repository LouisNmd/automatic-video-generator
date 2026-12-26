"""The hook engine (#188): candidates, free filters, a « viewer » judge, an « author » check and a ranking.

Today one hook is written in the same call as the whole script. The reading of #109 finds a hook that is *wrong*
(no question, unclear without sound, inexact); nothing finds one that is *correct but bland*. This module writes many
candidates from the facts that the fact-check confirmed (rules shared with the script, ``prompts/hook_rules.txt``),
filters them with code (free), has a separate reader drop and rewrite them, asks a judge who sees only
the sentence and the image what he understands and wonders, checks them against the real story, and ranks the
survivors two by two, in both orders.

It writes ``hook.json`` and **never changes the script**: any failure leaves the script as it is, with a warning.
The current hook of the script competes like any other candidate and may win. No score and no audience forecast:
this judge sorts, it does not predict.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Sequence
from functools import partial
from itertools import count
from pathlib import Path
from typing import Any, Literal

from loguru import logger

from ...connectors.claude import LLMClient, rate_limited
from ...core import costs, events
from ...core import run_state as rs
from ...core.config import Settings
from ...core.files import write_json_atomic
from ...core.prompt_files import include_shared, strip_prompt_comments
from ...core.script_models import Script, spoken_words
from ..factcheck.fact_checker import FactCheckReport
from .filters import (
    FINALISTS,
    MAX_AUTHOR_CHECKS,
    author_problems,
    describe,
    fallback_staging,
    fidelity_problems,
    filter_problems,
    hook_text,
    material_of,
    pick_finalists,
    ranking_pool,
    spoken_story,
    text_digest,
    unsaid_details,
    viewer_problems,
)
from .models import (
    AuthorCheck,
    Candidate,
    CandidateBatch,
    EditorReview,
    HookEntry,
    HookError,
    HookResult,
    MaterialItem,
    PairChoice,
    ViewerReading,
)
from .waves import Progress, together

# ------------------------------------------------------------------ what the model writes and answers


# ------------------------------------------------------------------ what hook.json holds


# ------------------------------------------------------------------ helpers


# ------------------------------------------------------------------ filters (code, free)


# ------------------------------------------------------------------ prompts

CANDIDATES_SYSTEM = """\
Tu écris l'accroche d'une vidéo verticale sur une histoire vraie, racontée en français. C'est la première phrase, lue \
sur la première image, souvent sans le son.

Avant d'écrire, trouve LE fait de ce récit qu'une personne d'aujourd'hui croirait impossible. Écris-le dans \
`strongest_fact`, avec l'évidence qu'il contredit dans `broken_belief`. Toutes les candidates partent de ce fait, ou \
d'un autre aussi fort ; jamais d'un détail, d'une exception ou d'une réaction secondaire.

{hook_rules}

{max_words} mots au plus, une seule phrase. Une année seulement si elle crée elle-même la surprise. Ni salutation, ni \
annonce vide, ni humour. Un nom célèbre est permis s'il a un sens pour le spectateur.
Exemple sur une autre histoire : « Il franchit la ligne en tête du marathon après un trajet en voiture. »

La matière :
- Le récit est ta SEULE matière : chaque nom, nombre, lieu, geste et objet de l'accroche est dit par la voix dans au \
moins une scène, que tu cites dans `script_evidence` (scène et passage recopié). La liste des affirmations sert \
seulement à écarter ce qui n'est pas sûr. Une affirmation « douteuse » ne se dit que si la phrase dit elle-même \
« selon la légende » ou l'équivalent. Les affirmations fausses ou non vérifiées sont interdites.
- Les retouches (`edits`) ne servent qu'aux raccords (la scène 2, la chute) : elles n'ajoutent aucun fait.
- Chaque candidate est une seule scène : donne le plan (`shot`) et la mise en scène (`staging`) de la scène 0, le \
bruit lié à l'action, la question ouverte, le numéro de la scène du récit qui y répond, et les retouches que le \
récit demanderait (scène, avant, après, indispensable ou non).
- L'image est fixe : montre l'instant le plus fort, seuls la lumière et le décor vivent.

Le plan :
{image_rules}

Écris exactement {count} candidates, dont au moins une question (`form: question`) et une affirmation."""

EDITOR_SYSTEM = (
    "Tu es relecteur de langue française pour des vidéos verticales sur des histoires vraies. Tu ne fais pas plaisir "
    "à l'auteur : beaucoup de ces accroches sont moyennes.\n"
    "A. ÉCARTE une accroche si elle porte sur un détail, une exception ou une réaction secondaire ; si un évènement "
    "banal donnerait la même phrase ; si elle dévoile l'explication ; si elle est trompeuse lue seule ; si elle "
    "suppose quelqu'un connu ; si ses deux parties n'ont pas de rapport évident ; si elle résume tout sans rien faire "
    "ressentir ; si aucune de ses informations n'étonne à elle seule ; si c'est une question de cours, ou une "
    "question à réponse ordinaire.\n"
    "B. RÉÉCRIS celles qui restent comme un bon conteur les dirait à un ami. Refais la phrase entière si un mot sonne "
    "écrit, traduit, familier ou administratif. Garde le même fait. Retire la moitié de phrase dont on peut se "
    "passer. N'ajoute aucun fait, nombre, nom ni geste absent du récit. Une seule phrase, {max_words} mots au plus. "
    "Essaie d'enlever chaque partie : si la surprise n'y perd rien, enlève-la ; une seconde information ne reste que "
    "si elle étonne autant que la première. Si ta version sonne moins naturelle à voix haute que l'originale, ou si "
    "l'originale est déjà bonne, garde l'originale.\n"
    "Réponds pour chaque accroche, avec son numéro."
)

VIEWER_SYSTEM = (
    "Tu fais défiler des vidéos sur ton téléphone. Tu vois une image et tu lis une phrase, rien d'autre : tu ne "
    "connais ni le sujet, ni le titre, ni la suite. Réponds honnêtement, comme un spectateur curieux et pressé. "
    "Qui est dans la phrase ? Combien de personnes ou de groupes ne sais-tu pas identifier ? Quelle question te "
    "poses-tu ? Quelle fin imagines-tu ? Que devines-tu avec l'image seule ? Y a-t-il de l'humour ? Un nom de pays "
    "actuel désigne-t-il ici un territoire ancien ? Est-ce une question de cours ? La phrase est-elle lourde à dire à "
    "voix haute, et sur quel mot ? Un évènement banal pourrait-il donner exactement cette phrase, et lequel ? "
    "Croirais-tu à une vidéo de sciences ou de conseils plutôt qu'à une histoire vraie ? Un mot évoque-t-il autre "
    "chose que son sens ici ? Les deux parties de la phrase semblent-elles sans rapport ? La phrase suppose-t-elle "
    "connue une personne ou une chose ? Si c'est une question, une réponse banale vient-elle aussitôt ? La phrase "
    "explique-t-elle tout sans rien faire ressentir ?\n"
    "La vidéo qui suit dira qui sont les gens : « ce médecin », « cette femme », « il » désignent celui que montre "
    "l'image, c'est normal, comme l'absence de nom, de date ou de lieu. Ne réponds oui à un défaut que s'il est "
    "net et te gênerait vraiment : une phrase surprenante n'est pas pour autant trompeuse ni drôle."
)

AUTHOR_SYSTEM = (
    "Tu es l'auteur de cette vidéo : tu connais le récit et la vérification des faits. Un spectateur qui n'a vu que "
    "l'accroche et l'image décrit ce qu'il comprend et imagine. Compare avec le récit et réponds oui ou non à chaque "
    "question : sa fin imaginée est-elle la vraie chute ? Ce qu'il devine avec l'image seule est-il la vraie chute ? "
    "La phrase ou l'image montre-t-elle la cause de l'acte, alors que c'est la question ouverte ? La phrase "
    "donne-t-elle le comment, le pourquoi ou la ruse ? Dire l'issue est permis, et un acte avec son but aussi : "
    "seule l'explication referme la question. Quelqu'un qui ne verrait que l'accroche croirait-il quelque chose de "
    "faux ? Le récit contient-il un fait nettement plus surprenant que celui de la phrase, et lequel ? La phrase "
    "porte-t-elle sur un point secondaire de la vidéo ? Une question en « comment » ou « pourquoi » annonce-t-elle une "
    "explication que le récit ne donne pas ? La phrase trompe-t-elle sur la durée ou l'enchaînement des évènements ? "
    "Le récit contient-il la réponse à la question ouverte, avec "
    "et sans les retouches proposées ? Une question qui suppose quelque chose de faux fait croire du faux. "
    "L'accroche cite-t-elle un détail qu'aucune scène ne dit ? Une retouche ajoute-t-elle un fait ? Tu juges "
    "l'accroche, pas le récit."
)

PAIR_SYSTEM = (
    "Tu fais défiler des vidéos. Deux accroches (phrase + image) te sont proposées, A et B. Tu ne connais ni le sujet "
    "ni la suite. Laquelle te surprend le plus ? À surprise égale, choisis la phrase la plus naturelle à dire. Réponds "
    "A ou B, même si la différence est mince."
)


def candidates_prompt(script: Script, material: list[MaterialItem], settings: Settings) -> tuple[str, str]:
    system = strip_prompt_comments(include_shared(CANDIDATES_SYSTEM)).format(
        max_words=settings.project.max_hook_words, count=settings.hook.candidates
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
        self.progress = Progress()

    @property
    def model(self) -> str:
        return self.settings.hook.model

    # -- steps -----------------------------------------------------------------

    def write_candidates(self, script: Script, material: list[MaterialItem]) -> CandidateBatch:
        system, user = candidates_prompt(script, material, self.settings)
        try:
            # Twelve candidates with their shots, plus the model's thinking: 16,000 tokens cut the answer (#442).
            budget = self.settings.llm.script_max_output_tokens
            batch = self.llm.parse(system, user, CandidateBatch, model=self.model, max_tokens=budget)
        except Exception as e:
            raise HookError(f"Les accroches n'ont pas pu être écrites : {e}") from e
        return batch

    def edit(self, script: Script, entries: list[HookEntry]) -> EditorReview:
        """One call for every candidate that passed the filters: the story and the sentences, nothing else."""
        story = "\n".join(f"Scène {i} : {line}" for i, line in enumerate(spoken_story(script)))
        sentences = "\n".join(f"{e.id}. « {e.text} »" for e in entries)
        system = EDITOR_SYSTEM.format(max_words=self.settings.project.max_hook_words)
        user = f"Récit (voix) :\n{story}\n\nAccroches :\n{sentences}"
        return self.llm.parse(system, user, EditorReview, model=self.model)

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
            script_hash=text_digest(script_raw),
            factcheck_hash=text_digest(report.model_dump(mode="json")),
            max_hook_words=self.settings.project.max_hook_words,
            material=material_of(report),
        )
        if not result.material:
            raise HookError(
                "Aucune affirmation confirmée dans la vérification des faits : rien d'où partir pour une accroche."
            )
        self.progress = Progress()
        with events.listening(self.progress.listen):
            self.progress.say("writing")
            with self.progress.step("writing"):
                batch = self.write_candidates(script, result.material)
            result.strongest_fact, result.broken_belief = batch.strongest_fact, batch.broken_belief
            entries = self._entries(script, batch.candidates)
            result.entries = entries
            self._filter(entries, report, spoken_story(script))
            with self.progress.step("editing"):
                self._edit(entries, script, report, result)
            with self.progress.step("viewer"):
                self._judge_as_viewer(entries, result)
            with self.progress.step("author"):
                self._check_as_author(entries, script, report, result)
            with self.progress.step("ranking"):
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
        current_staging = first.staging or fallback_staging(first.text)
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
    def _refuse(
        entry: HookEntry, stage: Literal["filters", "editor", "viewer", "author", "ranking"], reasons: list[str]
    ) -> None:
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

    def _edit(self, entries: list[HookEntry], script: Script, report: FactCheckReport, result: HookResult) -> None:
        """The separate reader drops and rewrites (#442). A rewrite the free filters refuse leaves the original.

        The current hook of the script may be dropped but is never rewritten: choosing it keeps the script as it is.
        """
        alive = self._alive(entries)
        if not alive:
            return
        self.progress.say("editing")
        try:
            review = self.edit(script, alive)
        except Exception as e:
            result.warnings.append(f"relecteur indisponible : les accroches gardent leur première version ({e})")
            return
        answers = {a.id: a for a in review.hooks}
        story = spoken_story(script)
        for entry in alive:
            answer = answers.get(entry.id)
            if answer is None:
                continue
            if answer.dropped:
                why = answer.reason.strip()
                self._refuse(entry, "editor", ["écartée par le relecteur" + (f" : {why}" if why else "")])
                continue
            rewrite = answer.rewrite.strip().strip("«»").strip()
            if entry.source == "current" or not rewrite or rewrite == entry.text:
                continue
            entry.original, entry.rewrite = entry.text, rewrite
            changed = entry.model_copy(update={"text": rewrite})
            others = [e for e in self._alive(entries) if e.id != entry.id]
            if filter_problems(changed, report, self.settings, others) or fidelity_problems(changed, story):
                continue
            entry.text = rewrite
            entry.form = "question" if rewrite.endswith("?") else "statement"

    def _alive(self, entries: list[HookEntry]) -> list[HookEntry]:
        return [e for e in entries if e.status != "refused"]

    def _ask(self, phase: str, calls: Sequence[Callable[[], Any]]) -> list[Any]:
        """The calls of one step, made together; the bar counts the answers."""
        if not calls:
            return []
        self.progress.say(phase, 0, len(calls))
        return together(calls, lambda done: self.progress.say(phase, done, len(calls)))

    def _unanswered(
        self, entry: HookEntry, stage: Literal["viewer", "author"], who: str, error: Exception, result: HookResult
    ) -> None:
        self._refuse(entry, stage, [f"le {who} n'a pas pu répondre : {error}"])
        if rate_limited(error):
            result.warnings.append(
                f"candidate {entry.id + 1} écartée sans avoir été jugée : limite de débit d'Anthropic atteinte. "
                "Relancez la recherche dans quelques minutes."
            )
        else:
            result.warnings.append(f"candidate {entry.id + 1} : réponse du {who} inutilisable")

    def _judge_as_viewer(self, entries: list[HookEntry], result: HookResult) -> None:
        alive = self._alive(entries)
        answers = self._ask("viewer", [partial(self.read_as_viewer, e) for e in alive])
        for entry, answer in zip(alive, answers, strict=True):
            if isinstance(answer, Exception):
                self._unanswered(entry, "viewer", "juge", answer, result)
                continue
            entry.viewer = answer
            problems = viewer_problems(answer)
            if problems:
                self._refuse(entry, "viewer", problems)

    def _check_as_author(
        self, entries: list[HookEntry], script: Script, report: FactCheckReport, result: HookResult
    ) -> None:
        alive = self._alive(entries)
        for entry in alive[MAX_AUTHOR_CHECKS:]:
            self._refuse(entry, "author", ["non contrôlée : trop de candidates restantes (économie d'appels)"])
        checked = alive[:MAX_AUTHOR_CHECKS]
        calls = [partial(self.check_as_author, e, script, report) for e in checked]
        for entry, answer in zip(checked, self._ask("author", calls), strict=True):
            if isinstance(answer, Exception):
                self._unanswered(entry, "author", "contrôle", answer, result)
                continue
            entry.author = answer
            problems = author_problems(answer, entry.text.endswith("?"))
            if problems:
                self._refuse(entry, "author", problems)

    def _rank(self, entries: list[HookEntry], result: HookResult) -> None:
        pool = ranking_pool(self._alive(entries))
        for entry in self._alive(entries):
            if entry not in pool:
                self._refuse(entry, "ranking", ["non classée : trop de candidates restantes (économie d'appels)"])
        points = {e.id: 0 for e in pool}
        # Both orders: the position of a sentence must not decide.
        pairs = [(a, b, x, y) for i, a in enumerate(pool) for b in pool[i + 1 :] for x, y in ((a, b), (b, a))]
        answers = self._ask("ranking", [partial(self.compare, x, y) for _, _, x, y in pairs])
        for (a, b, first, second), answer in zip(pairs, answers, strict=True):
            if isinstance(answer, Exception):
                points[first.id] += 1
                points[second.id] += 1
                why = "limite de débit d'Anthropic atteinte" if rate_limited(answer) else "réponse inutilisable"
                result.warnings.append(f"comparaison {a.id + 1}/{b.id + 1} : {why} ({answer})")
                continue
            points[(first if answer == "A" else second).id] += 2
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


# ------------------------------------------------------------------ files


HISTORY = "hook_history.json"
#: A ``hook.json`` that cannot be read is set aside under this name before a new search replaces it.
UNREADABLE = "hook_illisible_{n}.json"
#: How many earlier searches stay consultable (the finalists only: the refused ones are in no one's way).
MAX_HISTORY = 5


def keep_previous(run_dir: Path) -> None:
    """Before a new search overwrites ``hook.json``: keep its finalists to look at them again (#190)."""
    previous = HookResult.load(run_dir)
    if previous is None:
        cause = HookResult.unreadable(run_dir)
        if cause:
            n = next(n for n in count(1) if not (run_dir / UNREADABLE.format(n=n)).exists())
            shutil.copy2(run_dir / rs.HOOK, run_dir / UNREADABLE.format(n=n))
            logger.warning(f"hook.json illisible, copié dans {UNREADABLE.format(n=n)} : {cause}")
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
