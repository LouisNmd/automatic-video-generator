"""Does the story still hold once a false claim has been rewritten (#527)? One short call, before the paid search.

A correction from the fact-check is a statement written without the neighbouring scenes: it can break a « pourtant »,
contradict the payoff or take away what the hook announces.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core.config import Settings, resource_path
from ...core.script_models import Essential
from ...core.script_plan import ScriptPlan

SYSTEM = "prompts/coherence_system.txt"


class Coherence(BaseModel):
    """The judgement on the whole corrected script."""

    scenes_follow: bool = Field(description="Chaque scène s'enchaîne avec la précédente, liaisons comprises.")
    all_introduced: bool = Field(description="Aucune personne, lieu ou objet utilisé sans avoir été présenté.")
    hook_and_payoff_hold: bool = Field(description="L'accroche est tenue et la chute y répond.")
    subject_holds: bool = Field(description="Le sujet tient encore sans l'affirmation fausse.")
    reproaches: list[str] = Field(description="Un défaut précis par phrase ; liste vide si tout tient.")
    essentials: list[Essential] | None = Field(description="Les informations à retenir mises à jour, sinon null.")
    plan: ScriptPlan | None = Field(description="Le plan mis à jour, sinon null.")

    @property
    def coherent(self) -> bool:
        return self.scenes_follow and self.all_introduced and self.hook_and_payoff_hold and self.subject_holds


def check(llm: LLMClient, settings: Settings, topic: str, before: dict[str, Any], after: dict[str, Any]) -> Coherence:
    """Judge ``after``, the script with its rewritten scenes, knowing what was there ``before``."""
    changed = [
        f"- scène {i + 1} : « {a.get('text')} » est devenue « {b.get('text')} »"
        for i, (a, b) in enumerate(zip(before.get("scenes") or [], after.get("scenes") or [], strict=False))
        if a.get("text") != b.get("text")
    ]
    keys = ("hook", "essentials", "plan")
    script = {key: after.get(key) for key in keys}
    script["scenes"] = [{"scene": i + 1, "text": s.get("text")} for i, s in enumerate(after.get("scenes") or [])]
    user = (
        f"Sujet : {topic}\n\nPhrases réécrites :\n" + "\n".join(changed) + "\n\nScript corrigé :\n"
        f"{json.dumps(script, ensure_ascii=False, indent=2)}"
    )
    system = resource_path(SYSTEM).read_text(encoding="utf-8")
    return llm.parse(system, user, Coherence, model=settings.review.model)
