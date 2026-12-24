"""Proposes the drawn shot of one scene added by hand (#300). Nothing is saved here: the person accepts it."""

from __future__ import annotations

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core.config import Settings
from ...core.prompt_files import load_system_prompt
from ...core.script_models import Script, Shot, Staging
from ...core.script_rules import motion_problems


class ScenePlan(BaseModel):
    shot: Shot
    frame_fr: str = Field("", description="La traduction en français de `shot.frame`.")
    staging: Staging = Field(description="Description de la scène pour le moteur d'animation 2D.")


class PlanWriter:
    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 2) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts

    def write(self, script: Script, index: int) -> ScenePlan:
        """The shot and staging of scene ``index``, written from its text and its neighbours.

        Raises:
            RuntimeError: with a French message when no answer passes the rules.
        """
        system = load_system_prompt("plan_system.txt")
        user = _user_prompt(script, index)
        problems: list[str] = []
        for attempt in range(1, self.attempts + 1):
            again = f"\nTa version précédente ne respectait pas : {' ; '.join(problems)}" if problems else ""
            plan = self.llm.parse(system, user + again, ScenePlan)
            problems = _problems(script, index, plan)
            if not problems:
                return plan
            logger.warning(f"Plan refusé (essai {attempt}/{self.attempts}) : {problems}")
        raise RuntimeError(
            f"Plan impossible à écrire pour la scène {index + 1}. Rien n'a été enregistré : relancez, "
            "ou écrivez le plan à la main."
        )


def _problems(script: Script, index: int, plan: ScenePlan) -> list[str]:
    problems = [] if plan.shot.frame.strip() else ["image de départ vide"]
    unknown = sorted(set(plan.shot.characters) - {member.id for member in script.cast})
    if unknown:
        problems.append(f"personnages inconnus : {', '.join(unknown)}")
    scene = script.scenes[index].model_copy(update={"shot": plan.shot})
    return problems + motion_problems(index, scene, script)


def _user_prompt(script: Script, index: int) -> str:
    cast = "\n".join(f"- {c.id} ({c.name}) : {c.look}" for c in script.cast)
    lines = [f"Époque et lieu : {script.setting}", f"Personnages :\n{cast}", ""]
    for i in range(max(0, index - 2), min(len(script.scenes), index + 3)):
        scene = script.scenes[i]
        lines.append(f"Scène {i} (beat {scene.beat}) : {scene.text}")
        if i != index and scene.shot.frame:
            lines.append(f"  son plan : {scene.shot.frame}")
    lines += ["", f"Écris le plan de la scène {index}."]
    return "\n".join(lines)
