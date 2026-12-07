"""Thin wrapper around the Claude API (Anthropic SDK)."""

from __future__ import annotations

import json
from typing import Any

import anthropic
from loguru import logger

from .config import Settings


class LLMClient:
    """Single entry point for every LLM call of the pipeline."""

    def __init__(self, settings: Settings) -> None:
        if not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY manquant : ajoutez-le dans .env")
        self.settings = settings
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    def complete(self, system: str, user: str, *, model: str | None = None) -> str:
        """Send one system + user message and return the text of the answer.

        Claude 5.x models reject ``temperature``/``top_p``, so none is sent.
        """
        model = model or self.settings.llm.model
        logger.debug(f"Calling Claude model {model}")
        response = self._client.messages.create(
            model=model,
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=self.settings.llm.max_tokens,
        )
        if response.stop_reason == "max_tokens":
            logger.warning("Claude response was cut by max_tokens")
        return "".join(block.text for block in response.content if block.type == "text")


def extract_json(text: str) -> Any:
    """Parse the first JSON object found in ``text``.

    Raises:
        ValueError: if no valid JSON object is present.
    """
    start = text.find("{")
    end = text.rfind("}") + 1
    if start == -1 or end == 0:
        raise ValueError("No JSON found in LLM response")
    try:
        return json.loads(text[start:end])
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in LLM response: {e}") from e
