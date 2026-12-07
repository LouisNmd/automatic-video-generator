"""Script generator using Claude for historical anecdotes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from .config import Settings, project_path
from .llm import LLMClient, extract_json


class ScriptGenerator:
    """Generate structured scripts for faceless videos."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def generate(self, topic: str, output_path: Path) -> dict[str, Any]:
        """Generate a structured script and save it as JSON."""
        logger.info(f"Generating script for topic: {topic}")
        script = self._generate_script(topic)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(script, f, ensure_ascii=False, indent=2)

        logger.info(f"Script saved to {output_path}")
        return script

    @retry(
        retry=retry_if_exception_type(ValueError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    def _generate_script(self, topic: str) -> dict[str, Any]:
        system_prompt = self._load_system_prompt()
        user_prompt = f"Sujet : {topic}\n\nGénère le script structuré en JSON."
        response_text = self.llm.complete(system_prompt, user_prompt)
        script = extract_json(response_text)
        if not isinstance(script, dict) or not script.get("scenes"):
            raise ValueError("Script JSON has no scenes")
        return script

    def _load_system_prompt(self) -> str:
        prompt_path = project_path("prompts/script_system.txt")
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8")
        return self._default_system_prompt()

    @staticmethod
    def _default_system_prompt() -> str:
        return (
            "Tu es un expert en anecdotes historiques surprenantes. "
            "Génère un script en français pour une vidéo faceless de 45-60 secondes. "
            "Réponds UNIQUEMENT en JSON valide avec la structure : "
            '{"title": "...", "hook": "...", "scenes": [{"text": "...", "visual_query": "...", "duration_estimate": 5}]}'
        )
