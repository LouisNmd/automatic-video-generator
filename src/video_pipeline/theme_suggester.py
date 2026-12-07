"""Theme suggester for historical anecdotes videos."""

from __future__ import annotations

from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from .config import Settings
from .llm import LLMClient, extract_json


class ThemeSuggester:
    """Suggest surprising historical themes using Claude."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    @retry(
        retry=retry_if_exception_type(ValueError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    def suggest(self, count: int = 10, seed: str | None = None) -> list[dict[str, str]]:
        """Suggest a list of theme ideas.

        Returns a list of dicts with keys: title, hook, angle.
        """
        logger.info(f"Generating {count} theme suggestions")
        raw = self.llm.complete(
            self._system_prompt(),
            self._user_prompt(count, seed),
            model=self.settings.llm.suggest_model,
        )
        themes = self._parse(raw)
        logger.success(f"Generated {len(themes)} theme suggestions")
        return themes

    @staticmethod
    def _system_prompt() -> str:
        return (
            "Tu es un expert en anecdotes historiques surprenantes et virales. "
            "Tu proposes des idées de thèmes pour des vidéos courtes faceless (TikTok / Shorts / Reels) en français. "
            "Chaque thème doit être insolite, vérifiable, et avoir un fort potentiel de hook. "
            "Réponds UNIQUEMENT en JSON valide, sans texte autour."
        )

    @staticmethod
    def _user_prompt(count: int, seed: str | None) -> str:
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

    @staticmethod
    def _parse(text: str) -> list[dict[str, str]]:
        data = extract_json(text)
        themes = data.get("themes", []) if isinstance(data, dict) else None
        if not isinstance(themes, list):
            raise ValueError("Invalid themes format")
        return themes
