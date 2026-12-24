"""Thin wrapper around the Claude API (Anthropic SDK)."""

from __future__ import annotations

import json
from typing import Any, TypeVar, cast

import anthropic
from loguru import logger
from pydantic import BaseModel, TypeAdapter

from . import costs
from .config import Settings, missing_setting

ModelT = TypeVar("ModelT", bound=BaseModel)

#: Basic web search: results are returned directly to the model.
WEB_SEARCH_TOOL = "web_search_20250305"


def _cut_message(budget: int, answer_chars: int, thinking_chars: int) -> str:
    """The French error for an answer stopped by the token limit (thinking counts in it)."""
    return (
        f"La réponse de Claude a été coupée : la limite de {budget} tokens (réflexion du modèle comprise) est atteinte "
        f"({thinking_chars} caractères de réflexion visibles, {answer_chars} caractères de réponse). "
        "Relancez ; si cela se répète, augmentez « Longueur maximale de l'écriture du script » dans les réglages "
        "(128000 au plus)."
    )


#: Stop reasons after which a structured answer cannot be trusted, with what to tell the user.
_UNUSABLE_STOPS = {
    "schema_enforcement_failed": "La réponse de Claude ne respecte pas le format demandé. Relancez.",
    "model_context_window_exceeded": (
        "La demande et la réponse dépassent ce que Claude peut lire en une fois (fenêtre de contexte). "
        "Raccourcissez le sujet ou l'angle, puis relancez."
    ),
}


def _json_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The ``output_config.format`` the SDK builds from ``output_format`` (same schema transformation)."""
    from anthropic.lib._parse._transform import transformed_json_schema

    return {"type": "json_schema", "schema": transformed_json_schema(TypeAdapter(schema))}


class LLMClient:
    """Single entry point for every LLM call of the pipeline."""

    def __init__(self, settings: Settings) -> None:
        if not settings.anthropic_api_key:
            raise ValueError(missing_setting("ANTHROPIC_API_KEY"))
        self.settings = settings
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    def _output_config(self, model: str) -> dict[str, Any]:
        """The effort to think with, sent explicitly: Sonnet 5.6 defaults to ``medium`` where 5.5 used ``high``.

        Nothing for Haiku, whose behaviour must not change.
        """
        return {} if "haiku" in model else {"effort": self.settings.llm.effort}

    def _final(self, **request: Any) -> Any:
        """Send a request as a stream and return the whole message.

        Every call is streamed: without streaming the SDK refuses any ``max_tokens`` above ~21,000 (« Streaming is
        required for operations that may take longer than 10 minutes »), whatever the answer's real length, and
        ``llm.max_tokens`` can be set higher in the app's settings. The answer and the billed usage are the same.
        """
        if config := self._output_config(request["model"]):
            request["output_config"] = config
        with self._client.messages.stream(**request) as stream:
            return stream.get_final_message()

    def complete(self, system: str, user: str, *, model: str | None = None) -> str:
        """Send one system + user message and return the text of the answer.

        Claude 5.x models reject ``temperature``/``top_p``, so none is sent.
        """
        model = model or self.settings.llm.model
        logger.debug(f"Calling Claude model {model}")
        response = self._final(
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
        # Streamed on purpose: without streaming the SDK refuses a budget above ~21,000 tokens, too little for a long
        # script once the model has thought. The JSON is read here, after stop_reason is known, so a cut answer is
        # reported (and its cost recorded) instead of failing inside the SDK on a half-written document.
        with self._client.messages.stream(
            model=model,
            system=system,
            messages=cast(Any, [{"role": "user", "content": user}]),
            max_tokens=budget,
            output_config=cast(Any, {"format": _json_format(schema), **self._output_config(model)}),
        ) as stream:
            response = stream.get_final_message()
        costs.record_claude(self.settings, model, response)
        answer = "".join(block.text for block in response.content if block.type == "text")
        if response.stop_reason == "max_tokens":
            thinking = sum(len(getattr(block, "thinking", "") or "") for block in response.content)
            logger.warning(
                f"Réponse coupée à {budget} tokens : {response.usage.output_tokens} tokens produits, "
                f"{thinking} caractères de réflexion visibles, {len(answer)} caractères de réponse"
            )
            raise ValueError(_cut_message(budget, len(answer), thinking))
        if response.stop_reason in _UNUSABLE_STOPS:
            raise ValueError(_UNUSABLE_STOPS[response.stop_reason])
        if response.stop_reason == "refusal" or not answer:
            raise ValueError(f"Réponse structurée inutilisable (stop_reason={response.stop_reason})")
        return schema.model_validate_json(answer)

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
            response = self._final(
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
