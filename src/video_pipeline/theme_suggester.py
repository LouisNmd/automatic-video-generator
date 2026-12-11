"""Theme suggester for historical anecdotes videos."""

from __future__ import annotations

from loguru import logger
from pydantic import BaseModel, Field

from .config import Settings
from .llm import LLMClient
from .script_models import Emotion


class Theme(BaseModel):
    title: str = Field(description="Titre court et accrocheur.")
    hook: str = Field(description="Phrase d'accroche d'une ligne.")
    angle: str = Field(description="L'angle surprenant, en une phrase.")
    emotion: Emotion = Field(
        default="surprise",
        description=(
            "L'émotion que cette histoire peut provoquer : awe (émerveillement), surprise ou tension. "
            "Jamais l'indignation : pas de sujet d'actualité ou politique traité pour mettre en colère."
        ),
    )
    estimated_seconds: int = Field(
        default=0,
        description=(
            "Durée en secondes qu'il faudrait pour raconter CLAIREMENT cette histoire, toutes les informations "
            "indispensables dites (entre 20 et 90)."
        ),
    )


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
            "et avoir un fort potentiel de hook. "
            "Le public est adolescent et adulte : aucun thème ni ton visant les jeunes enfants "
            "(comptines, histoires pour petits, personnages pour enfants). "
            "Pour chaque thème, indique l'émotion qu'il peut provoquer "
            "(émerveillement, surprise ou tension) : pas de colère fabriquée, pas de sujet d'actualité ou politique "
            "traité pour indigner."
        )

    def _user_prompt(self, count: int, seed: str | None) -> str:
        low, high = self.settings.project.target_duration_seconds
        prompt = (
            f"Propose {count} thèmes originaux de faits historiques insolites.\n"
            f"Chaque histoire doit avoir UN seul fil et pouvoir se raconter clairement en {low} à {high} secondes "
            "(environ une scène par information, sans épisodes annexes) : évite les affaires à rebondissements "
            "multiples (procès, commissions, polémiques qui s'enchaînent) qu'il faudrait résumer. "
            "Pour chaque thème, estime honnêtement dans `estimated_seconds` la durée qu'il faudrait pour le raconter "
            f"clairement : propose des sujets qui s'en approchent ({low} à {high} s)."
        )
        if seed:
            prompt += f"\nInspire-toi de cette direction : {seed}"
        return prompt
