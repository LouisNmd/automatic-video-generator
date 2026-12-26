"""« Construction » (#502): the four ideas of ``script.json`` > ``plan``, as the Script stage shows them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import run_state as rs
from ..core.script_plan import DEADLINE_LABELS, PLAN_LABELS
from ..engines.factcheck.fact_checker import FactCheckReport
from .run_views import PlanView

_WEAK = ("doubtful", "unverified")


def plan_view(run_dir: Path, script: dict[str, Any]) -> list[PlanView]:
    """Empty for a script without a plan. A proof whose scenes hold a weak claim says so."""
    plan = script.get("plan")
    if not isinstance(plan, dict):
        return []
    scenes = script.get("scenes") or []
    views = []
    for name, label in PLAN_LABELS.items():
        idea = plan.get(name)
        if not isinstance(idea, dict):
            continue
        carried = [i for i in idea.get("scenes") or [] if isinstance(i, int) and 0 <= i < len(scenes)]
        kind = DEADLINE_LABELS.get(str(idea.get("kind") or ""))
        weak = name == "proof" and _weak_claim(run_dir, scenes, carried)
        views.append(
            PlanView(
                label=f"{label} ({kind})" if kind else label,
                sentence=str(idea.get("sentence", "")),
                scenes=carried,
                warning="Une affirmation de ces scènes est douteuse ou non trouvée : voyez « Vérification »."
                if weak
                else None,
            )
        )
    return views


def _weak_claim(run_dir: Path, scenes: list[Any], carried: list[int]) -> bool:
    try:
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return False
    return any(
        check.verdict in _WEAK and check.scene in carried and check.claim in (scenes[check.scene].get("claims") or [])
        for check in report.checks
    )
