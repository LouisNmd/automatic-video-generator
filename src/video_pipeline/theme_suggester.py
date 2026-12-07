"""Theme suggester for historical anecdotes videos."""

from __future__ import annotations

from loguru import logger
from pydantic import BaseModel, Field

from .config import Settings
from .llm import LLMClient


class Theme(BaseModel):
    title: str = Field(description="Titre court et accrocheur.")
    hook: str = Field(description="Phrase d'accroche d'une ligne.")
    angle: str = Field(description="L'angle surprenant, en une phrase.")


class ThemeList(BaseModel):
    themes: list[Theme]


class ThemeSuggester:
    """Suggest surprising historical themes using Claude."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def suggest(self, count: int = 10, seed: str | None = None) -> list[dict[str, str]]:
        """Suggest a list of theme ideas (dicts with keys title, hook, angle)."""
        logger.info(f"Generating {count} theme suggestions")
        result = self.llm.parse(
            self._system_prompt(), self._user_prompt(count, seed), ThemeList, model=self.settings.llm.suggest_model
        )
        logger.success(f"Generated {len(result.themes)} theme suggestions")
        return [theme.model_dump() for theme in result.themes]

    @staticmethod
    def _system_prompt() -> str:
        return (
            "Tu es un expert en anecdotes historiques surprenantes et virales. "
            "Tu proposes des idées de thèmes pour des vidéos courtes faceless (TikTok / Shorts / Reels) en français. "
            "Chaque thème doit être insolite, bien documenté (pas de légende présentée comme un fait) "
            "et avoir un fort potentiel de hook."
        )

    @staticmethod
    def _user_prompt(count: int, seed: str | None) -> str:
        prompt = f"Propose {count} thèmes originaux de faits historiques insolites."
        if seed:
            prompt += f"\nInspire-toi de cette direction : {seed}"
        return prompt
