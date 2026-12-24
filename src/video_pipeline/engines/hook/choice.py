"""The choice of a hook as written in hook_choice.json, and where the fact-check of the changed scenes stands."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ...core import run_files
from ...core import run_state as rs
from ...core.files import read_model
from ...core.text import plain
from ..factcheck.fact_checker import OWN_WORDS, FactCheckReport, changed_scenes
from .filters import LEGEND

HOOK_CHOICE = "hook_choice.json"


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


def read_choice(run_dir: Path) -> HookChoice | None:
    return read_model(run_dir / HOOK_CHOICE, HookChoice)


def says_legend(text: str) -> bool:
    said = plain(text)
    return any(phrase in said for phrase in LEGEND)


class Reverification(BaseModel):
    """Where the fact-check of the scenes the choice changed stands (read from files, nothing paid)."""

    #: ``none`` (the choice changed no scene), ``pending`` (to check, paid), ``ok``, ``own_words`` (the person's own
    #: sentence, kept without a check: never a block), ``contested``.
    status: Literal["none", "pending", "ok", "own_words", "contested"]
    scenes: list[int] = Field(default_factory=list)
    #: French: the scene and the claim in question, with the explanation of the check.
    problems: list[str] = Field(default_factory=list)


def reverification(run_dir: Path, choice: HookChoice | None) -> Reverification:
    if choice is None or not choice.changed_scenes:
        return Reverification(status="none")
    try:
        raw = run_files.read_script(run_dir)
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return Reverification(status="pending", scenes=choice.changed_scenes)
    stale = [i for i in changed_scenes(raw, report) if i in choice.changed_scenes]
    if stale:
        return Reverification(status="pending", scenes=stale)
    scenes = raw.get("scenes") or []
    problems: list[str] = []
    own_words = False
    for check in report.checks:
        if check.scene not in choice.changed_scenes or check.verdict == "confirmed":
            continue
        # Kept without a check: not the same as a sentence a search looked at and could not confirm.
        if choice.kind == "edited" and check.scene == 0 and check.explanation == OWN_WORDS:
            own_words = True
            continue
        said = str(scenes[check.scene].get("text", "")) if check.scene < len(scenes) else ""
        if check.verdict == "doubtful" and says_legend(said):
            continue
        problems.append(
            f"Scène {check.scene + 1} : « {check.claim} » est {_VERDICTS.get(check.verdict, check.verdict)}. "
            f"{check.explanation}".strip()
        )
    passed: Literal["ok", "own_words"] = "own_words" if own_words else "ok"
    return Reverification(status="contested" if problems else passed, scenes=choice.changed_scenes, problems=problems)


_VERDICTS = {"false": "fausse", "doubtful": "douteuse", "unverified": "non vérifiée"}


Kind = Literal["finalist", "edited", "current"]
