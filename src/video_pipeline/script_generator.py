"""Script generator: a true historical story told as a hand-drawn cartoon short (Claude)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

from .config import Settings, resource_path
from .llm import LLMClient
from .script_models import MAX_CAST, Script, estimated_duration, validate_script


class ScriptGenerator:
    """Generate structured scripts for faceless videos."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 3) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts

    def generate(self, topic: str, output_path: Path, brief: str = "") -> dict[str, Any]:
        """Generate a script that passes :func:`validate_script` and save it as JSON.

        When a draft breaks a rule (number of scenes, length…), Claude is asked
        again with the list of problems.
        """
        logger.info(f"Generating script for topic: {topic}")
        system = self._load_system_prompt()
        user = self._user_prompt(topic, brief)
        problems: list[str] = []
        script: Script | None = None

        for attempt in range(1, self.attempts + 1):
            prompt = user
            if problems:
                prompt += "\n\nTa version précédente ne respectait pas ces règles, corrige-les :\n- " + "\n- ".join(
                    problems
                )
            script = self.llm.parse(system, prompt, Script)
            problems = validate_script(script, self.settings, require_motion=True)
            if not problems:
                break
            logger.warning(f"Script refusé (essai {attempt}/{self.attempts}) : {'; '.join(problems)}")

        assert script is not None
        if problems:
            logger.warning("Script conservé malgré : " + "; ".join(problems))

        # The editor's prompt fields are never written by generation: they stay out of script.json until edited.
        data = script.model_dump(exclude={"scenes": {"__all__": {"image_prompt", "motion_prompt"}}})
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            f"Script saved to {output_path} ({len(script.scenes)} scènes, "
            f"~{estimated_duration(script, self.settings):.0f}s estimées)"
        )
        return data

    def _user_prompt(self, topic: str, brief: str = "") -> str:
        low, high = self.settings.project.target_duration_seconds
        min_scenes, max_scenes = self.settings.project.scene_count
        rate = self.settings.project.words_per_second
        # The brief comes from a theme suggestion that nobody checked: an idea to keep, never a fact.
        angle = (
            "Angle à suivre (piste proposée, pas un fait vérifié : la vérification des faits passe après) :\n"
            f"{brief.strip()}\n"
            "Garde cette idée et cet angle. Une accroche proposée n'est qu'une inspiration : écris ta propre "
            "accroche, en respectant les contraintes ci-dessous, qui restent prioritaires.\n\n"
            if brief.strip()
            else ""
        )
        return (
            f"Sujet : {topic}\n\n"
            f"{angle}"
            f"Contraintes : {min_scenes} à {max_scenes} scènes ; "
            f"entre {round(low * rate)} et {round(high * rate)} mots au total "
            f"(voix-off de {low} à {high} secondes) ; "
            f"{self.settings.project.max_scene_words} mots maximum par scène ; "
            f"le hook (première phrase) fait {self.settings.project.max_hook_words} mots maximum, sans date ; "
            f"1 à {MAX_CAST} personnages dans cast ; les beats suivent l'ordre hook, context, stakes, turn, payoff."
        )

    @staticmethod
    def _load_system_prompt() -> str:
        return resource_path("prompts/script_system.txt").read_text(encoding="utf-8")
