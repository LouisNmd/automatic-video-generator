"""Correcting a scene the fact-check contested."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ...core import run_files
from ...core.run_state import (
    FACTCHECK,
)
from ...core.run_state import settings_of_run as rs_settings
from ...engines.factcheck.fact_checker import FactCheckReport
from ...workflow import editing
from ...workflow.planning import Plan, plan_stage
from ...workflow.validation import (
    StageState,
)
from ..context import (
    Api,
    answers,
)


class FactcheckFix(BaseModel):
    """The correction of a contested scene: its spoken text and the claims to check again."""

    text: str
    claims: list[str]
    #: The person ticked « ne change pas la prononciation » (#302).
    silent_voice: bool | None = None


class FactcheckFixed(BaseModel):
    check: editing.ScriptCheck
    stages: list[StageState]
    #: What checking the modified scenes again costs (nothing is paid here).
    plan: Plan
    #: French warnings (e.g. the text changed but not the claims).
    warnings: list[str] = Field(default_factory=list)


def register(app: FastAPI, api: Api) -> None:
    @app.put("/api/runs/{run}/scenes/{index}/factcheck-fix", response_model=FactcheckFixed)
    def fix_contested_scene(run: str, index: int, body: FactcheckFix) -> FactcheckFixed:
        """Correct the text and claims of a scene the fact-check contested, without leaving the stage.

        Same save path as ``PUT /script``; the stage « Script » stays validated when it was, the stage
        « Vérification » becomes stale (to be checked again, with a confirmation).
        """

        run_dir = api.editable(run)
        settings = rs_settings(run_dir, api.settings())
        try:
            report = FactCheckReport.load(run_dir / FACTCHECK)
        except (OSError, ValueError) as e:
            raise HTTPException(422, "Pas de vérification des faits à corriger pour cette vidéo.") from e
        if not any(c.scene == index and c.verdict != "confirmed" for c in report.checks):
            raise HTTPException(422, f"La scène {index + 1} n'a aucune affirmation fausse, douteuse ou non vérifiée.")
        raw_before = run_files.read_script(run_dir)
        before = (raw_before.get("scenes") or [{}] * (index + 1))[index] if index >= 0 else {}
        try:
            raw = editing.apply_patch(
                raw_before,
                editing.ScriptPatch(scenes=[editing.ScenePatch(index=index, text=body.text, claims=body.claims)]),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        check = editing.check_script(raw, settings)
        if not check.valid:
            raise HTTPException(422, check.error or "Script invalide")
        warnings = []
        if before.get("text", "").strip() != body.text.strip() and before.get("claims") == raw["scenes"][index].get(
            "claims"
        ):
            warnings.append(
                "Le texte a changé mais pas les affirmations : la vérification portera sur les anciennes affirmations."
            )
        with answers():
            states = editing.save_fixed_scene(run_dir, settings, raw_before, raw, bool(body.silent_voice))
        return FactcheckFixed(
            check=check, stages=states, plan=plan_stage(run_dir, settings, "factcheck"), warnings=warnings
        )
