"""The « Accroche » stage (#189): choose a finalist of the hook engine, show and apply its edits, check the facts again.

The engine (:mod:`video_pipeline.hook_engine`) never changes the script. Here the person chooses, and only this
module writes the script: scene 0 (text, shot, staging, claims, key word) and the ``hook`` field, plus the passages of
the other scenes the person accepted one by one. No scene is added, removed or moved. Nothing here calls an API.

Files (all in the run folder, relative names): ``hook_choice.json`` (what was chosen) and ``hook_before.json`` (the
script as it was before the choice, to go back to the previous text).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..core import run_state as rs
from ..core.config import Settings
from ..core.script_models import first_sentence, hook_sentence, hook_word_count
from ..effects import emphasis_problem
from ..fact_checker import FactCheckReport, changed_scenes
from ..hook_engine import LEGEND, Edit, HookEntry, HookResult, _plain, filter_problems
from ..motion_writer import write_json_atomic
from ..validation import revalidate_after_edit
from . import editing

HOOK_CHOICE = "hook_choice.json"
HOOK_BEFORE = "hook_before.json"

Kind = Literal["finalist", "edited", "current"]


class HookChoice(BaseModel):
    """What the person chose (``hook_choice.json``). The fingerprint of the stage is made of it."""

    kind: Kind
    entry_id: int | None = None
    text: str = ""
    family: str = ""
    form: str = ""
    #: Indexes (in the entry's ``edits``) of the edits applied and refused.
    accepted_edits: list[int] = Field(default_factory=list)
    refused_edits: list[int] = Field(default_factory=list)
    #: Scenes whose text or claims the choice changed (0-based): the fact-check checks only these again.
    changed_scenes: list[int] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    #: True when the hook is the one the script had before the choice.
    kept_current: bool = False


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


def read_choice(run_dir: Path) -> HookChoice | None:
    try:
        return HookChoice.model_validate_json((run_dir / HOOK_CHOICE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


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


def _legend(text: str) -> bool:
    said = _plain(text)
    return any(phrase in said for phrase in LEGEND)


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
    editing.keep_original(run_dir)
    write_json_atomic(run_dir / HOOK_BEFORE, raw)
    editing.save_script(run_dir, new)
    _write_choice(run_dir, choice)
    # The script stays validated when it was (the person is validating the very text they just chose).
    revalidate_after_edit(run_dir, settings, "script")
    return choice, check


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
    raw = editing.read_script(run_dir)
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
    if entry.claim:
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
    editing.save_script(run_dir, raw)
    before.unlink()
    (run_dir / HOOK_CHOICE).unlink(missing_ok=True)
    revalidate_after_edit(run_dir, settings, "script")


class Reverification(BaseModel):
    """Where the fact-check of the scenes the choice changed stands (read from files, nothing paid)."""

    #: ``none`` (the choice changed no scene), ``pending`` (to check, paid), ``ok``, ``contested``.
    status: Literal["none", "pending", "ok", "contested"]
    scenes: list[int] = Field(default_factory=list)
    #: French: the scene and the claim in question, with the explanation of the check.
    problems: list[str] = Field(default_factory=list)


def reverification(run_dir: Path, choice: HookChoice | None) -> Reverification:
    if choice is None or not choice.changed_scenes:
        return Reverification(status="none")
    try:
        raw = editing.read_script(run_dir)
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return Reverification(status="pending", scenes=choice.changed_scenes)
    stale = [i for i in changed_scenes(raw, report) if i in choice.changed_scenes]
    if stale:
        return Reverification(status="pending", scenes=stale)
    scenes = raw.get("scenes") or []
    problems: list[str] = []
    for check in report.checks:
        if check.scene not in choice.changed_scenes or check.verdict == "confirmed":
            continue
        said = str(scenes[check.scene].get("text", "")) if check.scene < len(scenes) else ""
        if check.verdict == "doubtful" and _legend(said):
            continue
        problems.append(
            f"Scène {check.scene + 1} : « {check.claim} » est {_VERDICTS.get(check.verdict, check.verdict)}. "
            f"{check.explanation}".strip()
        )
    return Reverification(status="contested" if problems else "ok", scenes=choice.changed_scenes, problems=problems)


_VERDICTS = {"false": "fausse", "doubtful": "douteuse", "unverified": "non vérifiée"}
