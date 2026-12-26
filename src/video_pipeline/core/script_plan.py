"""The four ideas that keep the viewer after the hook (#502): what Claude plans before it writes the scenes.

It sits on the story beats without replacing them. It is in no fingerprint of the voice or of the fact-check:
the facts it rests on are in ``claims``, like any other. A script written before it has no ``plan``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: Field of ``ScriptPlan`` → its name in French, in the order of the story.
PLAN_LABELS: dict[str, str] = {"novelty": "Nouveau", "belief": "Croyance", "deadline": "Échéance", "proof": "Preuve"}
DEADLINE_LABELS: dict[str, str] = {"delai": "délai", "consequence": "conséquence", "attente": "attente"}


class PlanIdea(BaseModel):
    sentence: str = Field(description="L'idée en une phrase simple (français).")
    scenes: list[int] = Field(description="Numéros (à partir de 0) des scènes qui la portent.")


class PlanDeadline(PlanIdea):
    kind: Literal["delai", "consequence", "attente"] = Field(
        description=(
            "delai : un délai réel de l'histoire ; consequence : une conséquence vraie (si ceci, alors cela) ; "
            "attente : une attente réelle, mesurée par les faits. Dans cet ordre de préférence."
        )
    )


class ScriptPlan(BaseModel):
    novelty: PlanIdea = Field(description="Nouveau : un fait qui étonne à lui seul, juste après l'accroche.")
    belief: PlanIdea = Field(description="Croyance : ce que le spectateur suppose vraiment, et pourquoi c'est faux.")
    deadline: PlanDeadline = Field(description="Échéance : annoncée tôt, puis tenue ou manquée. Jamais inventée.")
    proof: PlanIdea = Field(description="Preuve : qui l'a établi, quand, comment (vérifiable).")


def plan_problems(plan: ScriptPlan | None, beats: list[str]) -> list[str]:
    """The free checks on a script Claude has just written: a script edited by hand is never checked."""
    if plan is None:
        return ["plan absent : remplis novelty, belief, deadline et proof avant les scènes"]
    problems: list[str] = []
    for name in PLAN_LABELS:
        idea: PlanIdea = getattr(plan, name)
        if not idea.sentence.strip() or not idea.scenes:
            problems.append(f"plan.{name} : sentence ou scenes vide")
            continue
        unknown = [i for i in idea.scenes if not 0 <= i < len(beats)]
        if unknown:
            problems.append(f"plan.{name} renvoie à des scènes inexistantes : {', '.join(map(str, unknown))}")
    if problems:
        return problems
    if set(plan.proof.scenes) == {len(beats) - 1}:
        problems.append("plan.proof : la preuve vient avant la dernière phrase, pas seulement dans la dernière scène")
    deadline = sorted(set(plan.deadline.scenes))
    if beats[deadline[0]] == "payoff":
        problems.append("plan.deadline : l'échéance est annoncée avant la chute (dans stakes en général)")
    elif plan.deadline.kind != "consequence" and len(deadline) < 2:
        problems.append("plan.deadline : une scène annonce l'échéance, une autre plus loin la tient ou la manque")
    return problems
