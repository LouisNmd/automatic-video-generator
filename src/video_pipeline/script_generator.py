"""Script generator using LLM for historical anecdotes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings


class ScriptGenerator:
    """Generate structured scripts for faceless videos."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = self._init_client()

    def _init_client(self) -> Any:
        """Initialize the appropriate LLM client based on provider."""
        provider = self.settings.llm_provider.lower()
        if provider == "openai":
            from openai import OpenAI
            return OpenAI(api_key=self.settings.llm_api_key)
        if provider == "groq":
            from groq import Groq
            return Groq(api_key=self.settings.llm_api_key)
        if provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=self.settings.llm_api_key)
            return genai.GenerativeModel(self.settings.llm_model)
        raise ValueError(f"Unsupported LLM provider: {provider}")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def generate(self, topic: str, output_path: Path) -> dict[str, Any]:
        """Generate a structured script and save it as JSON."""
        logger.info(f"Generating script for topic: {topic}")
        system_prompt = self._load_system_prompt()
        user_prompt = f"Sujet : {topic}\n\nGénère le script structuré en JSON."

        response_text = self._call_llm(system_prompt, user_prompt)
        script = self._parse_script(response_text)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(script, f, ensure_ascii=False, indent=2)

        logger.info(f"Script saved to {output_path}")
        return script

    def _load_system_prompt(self) -> str:
        prompt_path = Path("prompts/script_system.txt")
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8")
        return self._default_system_prompt()

    def _default_system_prompt(self) -> str:
        return (
            "Tu es un expert en anecdotes historiques surprenantes. "
            "Génère un script en français pour une vidéo faceless de 45-60 secondes. "
            "Réponds UNIQUEMENT en JSON valide avec la structure : "
            '{"title": "...", "hook": "...", "scenes": [{"text": "...", "visual_query": "...", "duration_estimate": 5}]}'
        )

    def _call_llm(self, system: str, user: str) -> str:
        provider = self.settings.llm_provider.lower()
        if provider in ("openai", "groq"):
            completion = self._client.chat.completions.create(
                model=self.settings.llm_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=self.settings.llm.temperature,
                max_tokens=self.settings.llm.max_tokens,
            )
            return completion.choices[0].message.content or ""
        if provider == "gemini":
            response = self._client.generate_content(f"{system}\n\n{user}")
            return response.text
        raise RuntimeError("LLM call failed")

    def _parse_script(self, text: str) -> dict[str, Any]:
        """Extract and validate JSON from LLM response."""
        # Try to find JSON block
        start = text.find("{")
        end = text.rfind("}") + 1
        if start == -1 or end == 0:
            raise ValueError("No JSON found in LLM response")
        try:
            return json.loads(text[start:end])
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse script JSON: {e}")
            raise
