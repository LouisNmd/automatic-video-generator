"""Sonnet 5.6 (#453): the model, the explicit effort, the new stop reasons, the resumed search and the migration."""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2 as httpx
import pytest
from pydantic import BaseModel

from video_pipeline.app import store
from video_pipeline.connectors.claude import LLMClient
from video_pipeline.core import costs
from video_pipeline.core.config import Settings


class Box(BaseModel):
    title: str


def _stream(content: list[dict[str, Any]], stop_reason: str, model: str) -> bytes:
    """A whole answer as the API streams it."""
    start = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1},
    }  # fmt: skip
    events: list[tuple[str, dict[str, Any]]] = [("message_start", {"message": start})]
    for index, block in enumerate(content):
        events.append(("content_block_start", {"index": index, "content_block": block}))
        events.append(("content_block_stop", {"index": index}))
    delta = {"stop_reason": stop_reason, "stop_sequence": None}
    events.append(("message_delta", {"delta": delta, "usage": {"output_tokens": 5}}))
    events.append(("message_stop", {}))
    return b"".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode() for name, data in events)


def _client(settings: Settings, answers: list[tuple[list[dict[str, Any]], str]]) -> tuple[LLMClient, list[Any]]:
    """The real SDK over a fake HTTP server, and the request bodies it sent."""
    bodies: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        content, stop = answers[len(bodies) - 1]
        body = _stream(content, stop, bodies[-1]["model"])
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    llm = LLMClient.__new__(LLMClient)
    llm.settings = settings
    llm._client = anthropic.Anthropic(api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return llm, bodies


ANSWER = [{"type": "text", "text": '{"title":"t"}'}]


def _call(llm: LLMClient, method: str, model: str | None = None) -> Any:
    if method == "parse":
        return llm.parse("s", "u", Box, model=model)
    return getattr(llm, method)("s", "u", model=model)


def test_every_sonnet_use_is_5_6_by_default_and_haiku_stays() -> None:
    settings = Settings()
    sonnet = [settings.llm.model, settings.llm.suggest_model, settings.review.model, settings.hook.model,
              settings.titles.model, settings.factcheck.model]  # fmt: skip
    assert set(sonnet) == {"claude-sonnet-5-6"}
    assert settings.proofreading.model == "claude-haiku-5-5" and settings.llm.effort == "high"


@pytest.mark.parametrize("method", ["parse", "research"])
def test_the_effort_is_sent_to_sonnet_and_never_to_haiku(method: str) -> None:
    llm, bodies = _client(Settings(), [(ANSWER, "end_turn")] * 2)
    _call(llm, method)
    _call(llm, method, "claude-haiku-5-5")
    assert bodies[0]["model"] == "claude-sonnet-5-6" and bodies[0]["output_config"]["effort"] == "high"
    assert "effort" not in bodies[1].get("output_config", {})
    assert ("output_config" in bodies[1]) is (method == "parse"), "the format is still asked of Haiku"


def test_a_chosen_effort_is_the_one_sent() -> None:
    settings = Settings()
    settings.llm.effort = "medium"
    llm, bodies = _client(settings, [(ANSWER, "end_turn")])
    llm.parse("s", "u", Box)
    assert bodies[0]["output_config"]["effort"] == "medium"


@pytest.mark.parametrize(
    ("stop", "message"),
    [("schema_enforcement_failed", "format demandé"), ("model_context_window_exceeded", "fenêtre de contexte")],
)
def test_the_new_stop_reasons_are_refused_after_the_cost_is_recorded(
    stop: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[str] = []
    monkeypatch.setattr(costs, "record_claude", lambda _settings, model, _response: recorded.append(model))
    llm, _ = _client(Settings(), [(ANSWER, stop)])
    with pytest.raises(ValueError, match=message):
        llm.parse("s", "u", Box)
    assert recorded == ["claude-sonnet-5-6"]


def test_a_paused_search_is_resumed_with_the_earlier_turns_untouched() -> None:
    """Sonnet 5.6 answers 400 if the system prompt, the tools or an earlier message changed (#453)."""
    paused = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "q"}},
        {"type": "text", "text": "Je cherche."},
    ]
    llm, bodies = _client(Settings(), [(paused, "pause_turn"), ([{"type": "text", "text": "Vrai."}], "end_turn")])
    llm.research("s", "u")
    first, second = bodies
    for key in ("model", "system", "tools", "output_config", "max_tokens"):
        assert second[key] == first[key], key
    assert second["messages"][: len(first["messages"])] == first["messages"]
    resumed = second["messages"][-1]
    assert resumed["role"] == "assistant" and len(second["messages"]) == 2
    assert resumed["content"] == paused


def test_a_price_list_saved_without_5_6_prices_it_like_sonnet() -> None:
    settings = Settings()
    del settings.pricing.claude["claude-sonnet-5-6"]
    assert costs.claude_price(settings, "claude-sonnet-5-6") == settings.pricing.claude["claude-sonnet-5-5"]


def test_the_stored_5_5_models_move_once() -> None:
    old = {
        "llm": {"model": "claude-sonnet-5-5", "suggest_model": "claude-haiku-5-5"},
        "review": {"model": "claude-sonnet-5-5"},
        "hook": {"model": "claude-sonnet-5-5"},
        "titles": {"model": "claude-sonnet-5-5"},
        "factcheck": {"model": "claude-opus-5-5"},
    }
    store.settings_path().parent.mkdir(parents=True, exist_ok=True)
    store.settings_path().write_text(json.dumps(old), encoding="utf-8")
    # A Mac where the earlier migrations already ran: the new one must still run.
    store.save_config(store.AppConfig(caption_font_migrated=True, reading_limit_migrated=True,
                                      music_level_migrated=True, hook_words_migrated=True))  # fmt: skip
    store.migrate_settings()
    data = store.stored_settings_data()
    assert data["llm"] == {"model": "claude-sonnet-5-6", "suggest_model": "claude-sonnet-5-6"}
    assert {data[s]["model"] for s in ("review", "hook", "titles")} == {"claude-sonnet-5-6"}
    assert data["factcheck"]["model"] == "claude-opus-5-5", "a model chosen by hand is kept"
    store.settings_path().write_text(json.dumps(old), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data() == old, "going back to 5.5 by hand is kept"
