"""Thin wrapper around the Claude API (Anthropic SDK)."""

from __future__ import annotations

import json
from typing import Any, TypeVar, cast

import anthropic
from loguru import logger
from pydantic import BaseModel, ValidationError

from . import costs
from .config import Settings, missing_setting

ModelT = TypeVar("ModelT", bound=BaseModel)

#: Basic web search: results are returned directly to the model.
WEB_SEARCH_TOOL = "web_search_20250305"


def _cut_message(budget: int) -> str:
    """The French error for an answer stopped by the token limit (thinking counts in it)."""
    return (
        f"La réponse de Claude a été coupée : la limite de {budget} tokens "
        "(réflexion du modèle comprise) est atteinte. "
        "Relancez ; si cela se répète, augmentez « Longueur maximale de l'écriture du script » dans les réglages "
        "(21000 au plus)."
    )


class LLMClient:
    """Single entry point for every LLM call of the pipeline."""

    def __init__(self, settings: Settings) -> None:
        if not settings.anthropic_api_key:
            raise ValueError(missing_setting("ANTHROPIC_API_KEY"))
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
        costs.record_claude(self.settings, model, response)
        if response.stop_reason == "max_tokens":
            logger.warning("Claude response was cut by max_tokens")
        return "".join(block.text for block in response.content if block.type == "text")

    def parse(
        self,
        system: str,
        user: str | list[dict[str, Any]],
        schema: type[ModelT],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> ModelT:
        """Ask for an answer matching ``schema`` (structured outputs) and return it validated.

        ``user`` is either text or a list of content blocks (text and images).

        Raises:
            ValueError: if Claude refused or the answer was cut off.
        """
        model = model or self.settings.llm.model
        logger.debug(f"Calling Claude model {model} for a {schema.__name__}")
        budget = max_tokens or self.settings.llm.max_tokens
        try:
            response = self._client.messages.parse(
                model=model,
                system=system,
                messages=cast(Any, [{"role": "user", "content": user}]),
                max_tokens=budget,
                output_format=schema,
            )
        except ValidationError as e:
            # When the answer is cut by max_tokens the SDK fails to read the half-written JSON before we can look at
            # stop_reason: an unfinished document is that failure, not a model mistake.
            if any(err["type"] == "json_invalid" for err in e.errors()):
                raise ValueError(_cut_message(budget)) from e
            raise
        costs.record_claude(self.settings, model, response)
        if response.stop_reason == "max_tokens":
            raise ValueError(_cut_message(budget))
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise ValueError(f"Réponse structurée inutilisable (stop_reason={response.stop_reason})")
        return response.parsed_output

    def research(
        self, system: str, user: str, *, model: str | None = None, max_searches: int = 5
    ) -> tuple[str, list[dict[str, str]]]:
        """Let Claude search the web, and return its answer and the sources it used.

        Returns:
            The answer text, and the cited sources (``title``/``url``), most
            cited first. Pages that were found but never cited come last.
        """
        model = model or self.settings.llm.model
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        tools = [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": max_searches}]
        text_parts: list[str] = []
        cited: dict[str, dict[str, Any]] = {}
        found: dict[str, str] = {}

        for _ in range(5):  # a long search turn can be paused by the API
            response = self._client.messages.create(
                model=model,
                system=system,
                messages=cast(Any, messages),
                tools=cast(Any, tools),
                max_tokens=self.settings.llm.max_tokens,
            )
            costs.record_claude(self.settings, model, response)
            for block in response.content:
                if block.type == "text":
                    text_parts.append(block.text)
                    for citation in getattr(block, "citations", None) or []:
                        url = getattr(citation, "url", None)
                        if url:
                            entry = cited.setdefault(url, {"title": getattr(citation, "title", "") or url, "count": 0})
                            entry["count"] += 1
                elif block.type == "web_search_tool_result" and isinstance(block.content, list):
                    for result in block.content:
                        found.setdefault(result.url, result.title)
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})

        sources = [
            {"title": entry["title"], "url": url}
            for url, entry in sorted(cited.items(), key=lambda kv: -kv[1]["count"])
        ]
        sources += [{"title": title, "url": url} for url, title in found.items() if url not in cited]
        return "".join(text_parts), sources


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
