"""LLMClient.parse: streamed structured answers, a clear French error when cut, and the script's own budget."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from video_pipeline import costs
from video_pipeline.config import LLMConfig, Settings
from video_pipeline.llm import LLMClient


class Box(BaseModel):
    title: str
    items: list[str]


class FakeStream:
    def __init__(self, response: Any) -> None:
        self.response = response

    def __enter__(self) -> FakeStream:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def get_final_message(self) -> Any:
        return self.response


class FakeMessages:
    def __init__(self, text: str, *, stop_reason: str = "end_turn", thinking: str = "") -> None:
        content = [SimpleNamespace(type="thinking", thinking=thinking)] if thinking else []
        content.append(SimpleNamespace(type="text", text=text))
        usage = SimpleNamespace(input_tokens=100, output_tokens=900, server_tool_use=None)
        self.response = SimpleNamespace(id="msg_1", stop_reason=stop_reason, content=content, usage=usage)
        self.calls: list[dict[str, Any]] = []

    def stream(self, **kwargs: Any) -> FakeStream:
        self.calls.append(kwargs)
        return FakeStream(self.response)


def client(messages: FakeMessages) -> LLMClient:
    llm = LLMClient.__new__(LLMClient)
    llm.settings = Settings()
    llm._client = SimpleNamespace(messages=messages)  # type: ignore[assignment]
    return llm


def test_a_complete_answer_is_validated() -> None:
    assert client(FakeMessages('{"title":"t","items":["a"]}')).parse("s", "u", Box) == Box(title="t", items=["a"])


def test_the_request_is_streamed_with_the_json_schema_and_the_budget() -> None:
    messages = FakeMessages('{"title":"t","items":[]}')
    client(messages).parse("s", "u", Box, max_tokens=64000)
    call = messages.calls[0]
    assert call["max_tokens"] == 64000
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert set(call["output_config"]["format"]["schema"]["properties"]) == {"title", "items"}
    assert "output_format" not in call


def test_a_cut_answer_is_a_clear_french_error_with_what_was_produced() -> None:
    messages = FakeMessages('{"title":"Le méca', stop_reason="max_tokens", thinking="x" * 300)
    with pytest.raises(ValueError, match=r"coupée.*64000 tokens.*300 caractères de réflexion.*17 caractères"):
        client(messages).parse("s", "u", Box, max_tokens=64000)


def test_a_cut_answer_still_records_its_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[Any] = []
    monkeypatch.setattr(costs, "record_claude", lambda settings, model, response: recorded.append(response))
    with pytest.raises(ValueError):
        client(FakeMessages("{", stop_reason="max_tokens")).parse("s", "u", Box)
    assert len(recorded) == 1


def test_an_answer_that_does_not_match_the_schema_is_not_hidden() -> None:
    with pytest.raises(ValidationError):
        client(FakeMessages('{"title":3}')).parse("s", "u", Box)


def test_a_refusal_is_reported() -> None:
    with pytest.raises(ValueError, match="refusal"):
        client(FakeMessages("", stop_reason="refusal")).parse("s", "u", Box)


def test_the_script_budget_is_large_and_within_the_model_limit() -> None:
    llm = Settings().llm
    assert llm.script_max_output_tokens >= 64000
    assert llm.script_max_output_tokens <= 128000


def test_the_old_capped_setting_of_the_app_is_ignored() -> None:
    # settings.json written by 0.8.0 holds ``script_max_tokens`` (21,000 at most): it must not cap the new budget.
    assert LLMConfig.model_validate({"script_max_tokens": 21000}).script_max_output_tokens == 64000


def test_the_script_budget_is_bounded() -> None:
    with pytest.raises(ValidationError):
        LLMConfig(script_max_output_tokens=200000)
    assert LLMConfig(script_max_output_tokens=128000).script_max_output_tokens == 128000


def test_the_script_generator_asks_for_the_script_budget() -> None:
    from video_pipeline.script_generator import ScriptGenerator

    seen: list[int | None] = []

    class Stop(Exception):
        pass

    class FakeLLM:
        def parse(self, system: str, user: Any, schema: type, **kw: Any) -> Any:
            seen.append(kw.get("max_tokens"))
            raise Stop

    generator = ScriptGenerator(Settings(), llm=FakeLLM())  # type: ignore[arg-type]
    with pytest.raises(Stop):
        generator.generate("Sujet", Path("/tmp/x/script.json"))
    assert seen == [Settings().llm.script_max_output_tokens]


def test_the_sdk_schema_helper_still_exists() -> None:
    # A private SDK helper: if an SDK update moves it, this test says so before the app breaks.
    from anthropic.lib._parse._transform import transformed_json_schema  # noqa: F401


def _sse(stop_reason: str, text: str) -> bytes:
    import json

    events = [
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_x", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                           "usage": {"output_tokens": 64000}}),
        ("message_stop", {"type": "message_stop"}),
    ]  # fmt: skip
    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events)


@pytest.mark.parametrize(
    ("stop_reason", "text"), [("max_tokens", '{"title":"Le m'), ("end_turn", '{"title":"t","items":[]}')]
)
def test_the_real_sdk_streams_the_schema_and_never_parses_a_cut_answer_itself(stop_reason: str, text: str) -> None:
    """The real SDK, with a fake HTTP answer: checks the request body and that a cut JSON reaches our own check."""
    import json

    import anthropic
    import httpx2 as httpx

    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=_sse(stop_reason, text))

    llm = LLMClient.__new__(LLMClient)
    llm.settings = Settings()
    llm._client = anthropic.Anthropic(api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    if stop_reason == "max_tokens":
        with pytest.raises(ValueError, match="coupée"):
            llm.parse("s", "u", Box, max_tokens=64000)
    else:
        assert llm.parse("s", "u", Box, max_tokens=64000) == Box(title="t", items=[])
    body = bodies[0]
    assert body["stream"] is True
    assert body["max_tokens"] == 64000
    assert body["output_config"]["format"]["type"] == "json_schema"


def _sse_events(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    import json

    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events)


def test_research_is_streamed_so_a_large_budget_is_accepted_and_keeps_sources_and_citations() -> None:
    """Louis, 16 Dec 2026: « Streaming is required for operations that may take longer than 10 minutes » at the
    Vérification stage, with a ``llm.max_tokens`` above ~21,000. Through the real SDK with a fake HTTP answer."""
    import json

    import anthropic
    import httpx2 as httpx

    start = {
        "id": "msg_r",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 1},
    }
    result = {
        "type": "web_search_tool_result",
        "tool_use_id": "srv_1",
        "content": [
            {"type": "web_search_result", "url": "https://a.example/x", "title": "Page A", "encrypted_content": "e"}
        ],
    }
    citation = {
        "type": "web_search_result_location",
        "url": "https://a.example/x",
        "title": "Page A",
        "encrypted_index": "i",
        "cited_text": "c",
    }
    events = [
        ("message_start", {"type": "message_start", "message": start}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": result}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("content_block_start", {"type": "content_block_start", "index": 1,
                                 "content_block": {"type": "text", "text": "", "citations": []}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 1,
                                 "delta": {"type": "citations_delta", "citation": citation}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 1,
                                 "delta": {"type": "text_delta", "text": "Vrai."}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 1}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 50}}),
        ("message_stop", {"type": "message_stop"}),
    ]  # fmt: skip
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=_sse_events(events))

    settings = Settings()
    settings.llm.max_tokens = 64000  # refused by the SDK without streaming
    llm = LLMClient.__new__(LLMClient)
    llm.settings = settings
    llm._client = anthropic.Anthropic(api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    text, sources = llm.research("s", "u")
    assert text == "Vrai."
    assert sources == [{"title": "Page A", "url": "https://a.example/x"}]
    assert bodies[0]["stream"] is True and bodies[0]["max_tokens"] == 64000


def test_complete_is_streamed_too() -> None:
    import anthropic
    import httpx2 as httpx

    start = {
        "id": "msg_c",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 1},
    }
    events = [
        ("message_start", {"type": "message_start", "message": start}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": "ok"}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 2}}),
        ("message_stop", {"type": "message_stop"}),
    ]  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=_sse_events(events))

    settings = Settings()
    settings.llm.max_tokens = 64000
    llm = LLMClient.__new__(LLMClient)
    llm.settings = settings
    llm._client = anthropic.Anthropic(api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert llm.complete("s", "u") == "ok"
