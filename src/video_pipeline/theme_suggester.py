"""Theme suggester for historical anecdotes videos."""

from __future__ import annotations

import json
from typing import Any

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings


class ThemeSuggester:
    """Suggest surprising historical themes using an LLM."""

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
    def suggest(self, count: int = 10, seed: str | None = None) -> list[dict[str, str]]:
        """Suggest a list of theme ideas.

        Returns a list of dicts with keys: title, hook, angle.
        """
        logger.info(f"Generating {count} theme suggestions")
        system = self._system_prompt()
        user = self._user_prompt(count, seed)

        raw = self._call_llm(system, user)
        themes = self._parse(raw)
        logger.success(f"Generated {len(themes)} theme suggestions")
        return themes

    def _system_prompt(self) -> str:
        return (
            "Tu es un expert en anecdotes historiques surprenantes et virales. "
            "Tu proposes des idées de thèmes pour des vidéos courtes faceless (TikTok / Shorts / Reels) en français. "
            "Chaque thème doit être insolite, vérifiable, et avoir un fort potentiel de hook. "
            "Réponds UNIQUEMENT en JSON valide, sans texte autour."
        )

    def _user_prompt(self, count: int, seed: str | None) -> str:
        base = (
            f"Propose {count} thèmes originaux de faits historiques insolites.\n"
            "Pour chaque thème, fournis :\n"
            "- title : titre court et accrocheur\n"
            "- hook : phrase d'accroche de 1 ligne\n"
            "- angle : l'angle surprenant en une phrase\n\n"
            "Format exact :\n"
            '{"themes": [{"title": "...", "hook": "...", "angle": "..."}]}\n'
        )
        if seed:
            base += f"\nInspire-toi de cette direction : {seed}\n"
        return base

    def _call_llm(self, system: str, user: str) -> str:
        provider = self.settings.llm_provider.lower()
        if provider in ("openai", "groq"):
            completion = self._client.chat.completions.create(
                model=self.settings.llm_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.8,
                max_tokens=1500,
            )
            return completion.choices[0].message.content or ""
        if provider == "gemini":
            response = self._client.generate_content(f"{system}\n\n{user}")
            return response.text
        raise RuntimeError("LLM call failed")

    def _parse(self, text: str) -> list[dict[str, str]]:
        start = text.find("{")
        end = text.rfind("}") + 1
        if start == -1 or end == 0:
            raise ValueError("No JSON found in LLM response")
        data = json.loads(text[start:end])
        themes = data.get("themes", [])
        if not isinstance(themes, list):
            raise ValueError("Invalid themes format")
        return themes
