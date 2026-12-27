"""The « Accroche » stage (#189): choose a finalist of the hook engine, show and apply its edits, check the facts again.

The engine (:mod:`..engines.hook.hook_engine`) never changes the script. Here the person chooses, and only this
module writes the script: scene 0 (text, shot, staging, claims, key word) and the ``hook`` field, plus the passages of
the other scenes the person accepted one by one. No scene is added, removed or moved. Nothing here calls an API.

Files (all in the run folder, relative names): ``hook_choice.json`` (what was chosen) and ``hook_before.json`` (the
script as it was before the choice, to go back to the previous text), with ``hook_before_check.json`` (the fact-check
of that script, and what the script became): changing one's mind starts again from there and costs nothing (#465).

A finalist was checked before it was proposed, so choosing it takes its verdicts over; the person's own sentence is
kept as « non vérifiée » (Louis, 24 December 2026). Only when neither can be said is a paid check asked.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..core import run_files
from ..core import run_state as rs
from ..core.config import Settings
from ..core.emphasis import emphasis_problem
from ..core.files import read_model, write_json_atomic
from ..core.script_models import first_sentence, hook_sentence, hook_word_count
from ..engines.factcheck.fact_checker import FactCheckReport, adopt_hook, changed_scenes, own_words_check
from ..engines.hook.choice import HOOK_CHOICE, HookChoice, Kind, read_choice, says_legend
from ..engines.hook.filters import filter_problems, find_claim, text_digest
from ..engines.hook.models import Edit, HookEntry, HookResult
from . import editing
from .validation import revalidate_after_edit

HOOK_BEFORE = "hook_before.json"
HOOK_BEFORE_CHECK = "hook_before_check.json"


class BeforeCheck(BaseModel):
    """What goes with ``hook_before.json``."""

    #: Fingerprint of the script as the choice left it: while it is still that one, a new choice starts from before.
    script_after: str
    #: ``factcheck.json`` as it was for the script of ``hook_before.json``.
    factcheck: FactCheckReport | None = None


def _report(run_dir: Path) -> FactCheckReport | None:
    try:
        return FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return None


def _save_report(run_dir: Path, report: FactCheckReport) -> None:
    report.save(run_dir / rs.FACTCHECK)
    (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")


def forget_hook_check(run_dir: Path) -> None:
    """Mark scene 0 as not checked, so the next fact-check asks about it (and only about it). Under ``run.lock``."""
    report = _report(run_dir)
    if report is None:
        return
    report.scene_hashes.pop(0, None)
    report.script_hash = ""
    _save_report(run_dir, report)


def base_of(run_dir: Path) -> tuple[dict[str, Any], FactCheckReport | None]:
    """The script a choice starts from, with its fact-check.

    The script and fact-check of before the last choice, while nothing was changed since and the finalists are not
    those of a search made on the chosen script; else those of now (a hand correction is never overwritten, and a run
    without the copy behaves as before).
    """
    raw = run_files.read_script(run_dir)
    kept = read_model(run_dir / HOOK_BEFORE_CHECK, BeforeCheck)
    result = HookResult.load(run_dir)
    searched_since = result is not None and kept is not None and result.script_hash == kept.script_after
    unchanged = kept is not None and kept.script_after == text_digest(raw)
    if kept is not None and unchanged and not searched_since and (run_dir / HOOK_BEFORE).exists():
        before = json.loads((run_dir / HOOK_BEFORE).read_text(encoding="utf-8"))
        return before, kept.factcheck
    return raw, _report(run_dir)


class EditView(BaseModel):
    """One edit shown before / after, with whether it can be applied to the text as it is now."""

    index: int
    scene: int
    before: str
    after: str
    essential: bool
    applicable: bool
    scene_text: str = ""
    new_scene_text: str = ""


def _apply_edit(text: str, edit: Edit) -> str | None:
    """The scene text with the edit applied, or None when the passage to replace is not (exactly once) in it."""
    if not edit.before.strip():
        return f"{text.rstrip()} {edit.after.strip()}".strip()
    if text.count(edit.before) != 1:
        return None
    return text.replace(edit.before, edit.after)


def edit_views(raw: dict[str, Any], entry: HookEntry) -> list[EditView]:
    """The edits of a finalist as before / after against the script as it is now."""
    scenes = raw.get("scenes") or []
    views: list[EditView] = []
    for index, edit in enumerate(entry.edits):
        text = str(scenes[edit.scene].get("text", "")) if 0 <= edit.scene < len(scenes) else ""
        new = _apply_edit(text, edit) if 0 <= edit.scene < len(scenes) and edit.scene != 0 else None
        views.append(
            EditView(
                index=index,
                scene=edit.scene,
                before=edit.before,
                after=edit.after,
                essential=edit.essential,
                applicable=new is not None,
                scene_text=text,
                new_scene_text=new or "",
            )
        )
    return views


def choose(
    run_dir: Path,
    settings: Settings,
    kind: Kind,
    entry_id: int | None = None,
    text: str | None = None,
    accepted_edits: list[int] | None = None,
) -> tuple[HookChoice, editing.ScriptCheck]:
    """Apply the choice to the script (atomically) and record it (see :func:`_build` for the arguments).

    Raises:
        ValueError: with a French message. Nothing is written then.
    """
    raw, new, choice, check = _build(run_dir, settings, kind, entry_id, text, accepted_edits)
    if kind == "current":
        _write_choice(run_dir, choice)
        return choice, check
    report = base_of(run_dir)[1]
    adopted = None if report is None else _adopted(run_dir, raw, new, report, choice)
    editing.keep_original(run_dir)
    write_json_atomic(run_dir / HOOK_BEFORE, raw)
    editing.save_script(run_dir, new)
    saved = run_files.read_script(run_dir)
    before = BeforeCheck(script_after=text_digest(saved), factcheck=report)
    write_json_atomic(run_dir / HOOK_BEFORE_CHECK, before.model_dump())
    # An earlier choice may have written its own verdicts: without any to take over, the older report comes back.
    if report is not None and (adopted or report) != _report(run_dir):
        _save_report(run_dir, adopted or report)
    _write_choice(run_dir, choice)
    # The script stays validated when it was (the person is validating the very text they just chose).
    revalidate_after_edit(run_dir, settings, "script")
    if adopted is not None and not changed_scenes(saved, adopted):
        revalidate_after_edit(run_dir, settings, "factcheck")
    return choice, check


def _adopted(
    run_dir: Path, before: dict[str, Any], after: dict[str, Any], report: FactCheckReport, choice: HookChoice
) -> FactCheckReport | None:
    """The fact-check of the chosen script when nothing has to be asked, else None (a paid check is then offered)."""
    if choice.kind == "edited":
        return adopt_hook(report, before, after, [own_words_check(after["scenes"][0]["text"])])
    result = HookResult.load(run_dir)
    entry = None if result is None else next((e for e in result.entries if e.id == choice.entry_id), None)
    if result is None or entry is None or entry.author is None:
        return None
    # The very report the search read, and it matched the script.
    if result.factcheck_hash != text_digest(report.model_dump(mode="json")) or changed_scenes(before, report):
        return None
    if entry.source == "current":
        checks = [c for c in report.checks if c.scene == 0]
    else:
        found = find_claim(report, entry.claim_scene, entry.claim)
        checks = [] if found is None else [found]
        if not checks:
            return None
    legend = says_legend(entry.text)
    if not all(c.verdict == "confirmed" or (c.verdict == "doubtful" and legend) for c in checks):
        return None
    return adopt_hook(report, before, after, checks)


def _same_sentence(a: str, b: str) -> bool:
    """Equal but for spaces and the closing punctuation."""
    first, second = (re.sub(r"\s+", " ", t).strip().rstrip(".!?… ") for t in (a, b))
    return first == second


class Preview(BaseModel):
    """What a choice would give, without writing anything (the screen shows it while the person types)."""

    #: Spoken words of the hook and the limit of the settings, counted here: the front computes nothing.
    words: int
    max_words: int
    check: editing.ScriptCheck
    warnings: list[str] = Field(default_factory=list)
    changed_scenes: list[int] = Field(default_factory=list)


def preview(
    run_dir: Path,
    settings: Settings,
    kind: Kind,
    entry_id: int | None = None,
    text: str | None = None,
    accepted_edits: list[int] | None = None,
) -> Preview:
    """The same checks as :func:`choose`, writing nothing.

    Raises:
        ValueError: with a French message (the reason the choice is refused).
    """
    _, _, choice, check = _build(run_dir, settings, kind, entry_id, text, accepted_edits)
    return Preview(
        words=hook_word_count(choice.text),
        max_words=settings.project.max_hook_words,
        check=check,
        warnings=choice.warnings,
        changed_scenes=choice.changed_scenes,
    )


def _build(
    run_dir: Path,
    settings: Settings,
    kind: Kind,
    entry_id: int | None = None,
    text: str | None = None,
    accepted_edits: list[int] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], HookChoice, editing.ScriptCheck]:
    """The script before and after a choice, the choice and the check of the new script (nothing is written).

    Args:
        kind: ``finalist``, ``edited`` (a finalist whose sentence the person rewrote) or ``current`` (keep the hook).
        entry_id: the finalist (an id of ``HookResult.finalists``).
        text: the person's own sentence, for ``edited``.
        accepted_edits: indexes of the edits the person accepted, one by one; the others are refused.

    Raises:
        ValueError: with a French message: unknown finalist, an essential edit refused or not applicable, a script
            that is no longer valid. Nothing is written then.
    """
    raw = run_files.read_script(run_dir) if kind == "current" else base_of(run_dir)[0]
    scenes = raw.get("scenes") or []
    if not scenes:
        raise ValueError("Le script n'a aucune scène.")
    if kind == "current":
        choice = HookChoice(
            kind="current",
            text=hook_sentence(str(scenes[0].get("text", ""))).sentence,
            kept_current=True,
            family="current",
        )
        return raw, raw, choice, editing.check_script(raw, settings)

    result = HookResult.load(run_dir)
    if result is None:
        raise ValueError("Lance d'abord la recherche d'accroche : il n'y a pas encore de finaliste.")
    entry = next((e for e in result.entries if e.id == entry_id and e.id in result.finalists), None)
    if entry is None:
        raise ValueError("Cette accroche n'est pas l'une des finalistes.")
    sentence = (text if kind == "edited" and text is not None else entry.text).strip()
    if not sentence:
        raise ValueError("La phrase d'accroche est vide.")
    if kind == "edited" and _same_sentence(sentence, entry.text):
        kind, sentence = "finalist", entry.text.strip()
    accepted = sorted(set(accepted_edits or []))
    views = edit_views(raw, entry)
    if any(i < 0 or i >= len(views) for i in accepted):
        raise ValueError("Retouche inconnue.")
    refused = [v.index for v in views if v.index not in accepted]
    for view in views:
        if view.essential and view.index in refused:
            raise ValueError(
                f"La retouche de la scène {view.scene + 1} est indispensable (sans elle, l'histoire ne répond plus "
                "à l'accroche) : cette accroche ne peut pas être prise sans elle."
            )
        if view.index in accepted and not view.applicable:
            raise ValueError(
                f"La retouche de la scène {view.scene + 1} ne s'applique plus : le passage « {view.before} » "
                "n'est pas (exactement une fois) dans le texte actuel."
            )

    new = json.loads(json.dumps(raw))
    first = new["scenes"][0]
    first["text"] = sentence
    first["shot"] = {**(first.get("shot") or {}), **entry.shot.model_dump()}
    first["staging"] = entry.staging.model_dump()
    if kind == "edited":
        # The person's own sentence is what a check would be about.
        first["claims"] = [sentence]
    elif entry.claim:
        first["claims"] = [entry.claim]
    if str(first.get("emphasis") or "") and emphasis_problem(first["text"], str(first["emphasis"])):
        first["emphasis"] = None
    new["hook"] = first_sentence(first["text"])
    for view in views:
        if view.index in accepted:
            new["scenes"][view.scene]["text"] = view.new_scene_text

    check = editing.check_script(new, settings)
    if not check.valid:
        raise ValueError(check.error or "Le script ne serait plus valide avec cette accroche.")
    warnings = _warnings(run_dir, settings, new, entry, sentence)
    changed = [i for i, (a, b) in enumerate(zip(scenes, new["scenes"], strict=True)) if a != b]
    choice = HookChoice(
        kind=kind,
        entry_id=entry.id,
        text=hook_sentence(first["text"]).sentence,
        family=entry.family,
        form=entry.form,
        accepted_edits=accepted,
        refused_edits=refused,
        changed_scenes=changed,
        warnings=warnings,
        kept_current=entry.source == "current" and not changed,
    )
    return raw, new, choice, check


def _warnings(run_dir: Path, settings: Settings, raw: dict[str, Any], entry: HookEntry, sentence: str) -> list[str]:
    """The free filters of the engine, applied to the sentence as it is now: warnings, never a block."""
    try:
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return ["Pas de vérification des faits : l'accroche n'a pas pu être contrôlée."]
    probe = entry.model_copy(update={"text": sentence})
    return [f"Accroche : {problem}." for problem in filter_problems(probe, report, settings, [])]


def _write_choice(run_dir: Path, choice: HookChoice) -> None:
    write_json_atomic(run_dir / HOOK_CHOICE, choice.model_dump())


def revert(run_dir: Path, settings: Settings) -> None:
    """Go back to the script as it was before the choice, and forget the choice.

    Raises:
        ValueError: with nothing to go back to.
    """
    before = run_dir / HOOK_BEFORE
    if not before.exists():
        raise ValueError("Il n'y a pas de texte d'avant : l'accroche actuelle n'a pas été changée ici.")
    raw = json.loads(before.read_text(encoding="utf-8"))
    kept = read_model(run_dir / HOOK_BEFORE_CHECK, BeforeCheck)
    editing.save_script(run_dir, raw)
    before.unlink()
    (run_dir / HOOK_BEFORE_CHECK).unlink(missing_ok=True)
    (run_dir / HOOK_CHOICE).unlink(missing_ok=True)
    revalidate_after_edit(run_dir, settings, "script")
    if kept is not None and kept.factcheck is not None:
        _save_report(run_dir, kept.factcheck)
        if not changed_scenes(raw, kept.factcheck):
            revalidate_after_edit(run_dir, settings, "factcheck")


def retext(run_dir: Path, sentence: str) -> None:
    """The chosen hook now reads ``sentence``: its fact was corrected in the script (#527)."""
    choice = read_choice(run_dir)
    if choice is not None:
        _write_choice(run_dir, choice.model_copy(update={"text": hook_sentence(sentence).sentence}))
