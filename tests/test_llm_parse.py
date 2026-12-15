"""LLMClient.parse: an answer cut by the token limit gives a clear French error, and the script gets a bigger budget."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from video_pipeline.config import Settings
from video_pipeline.llm import LLMClient


class Box(BaseModel):
    title: str
    items: list[str]


class FakeMessages:
    def __init__(self, *, raises: Exception | None = None, stop_reason: str = "end_turn") -> None:
        self.raises = raises
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.raises:
            raise self.raises
        usage = SimpleNamespace(input_tokens=1, output_tokens=1)
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=Box(title="t", items=[]), usage=usage)


def client(messages: FakeMessages) -> LLMClient:
    llm = LLMClient.__new__(LLMClient)
    llm.settings = Settings()
    llm._client = SimpleNamespace(messages=messages)  # type: ignore[assignment]
    return llm


def test_a_truncated_json_becomes_a_clear_french_error() -> None:
    # Exactly what the SDK raises when max_tokens stops the answer in the middle of a string.
    with pytest.raises(Exception) as cut:
        Box.model_validate_json('{"title":"Le méca')
    messages = FakeMessages(raises=cut.value)
    with pytest.raises(ValueError, match=r"coupée.*16000 tokens.*réflexion"):
        client(messages).parse("s", "u", Box)


def test_a_stop_at_max_tokens_is_the_same_error() -> None:
    with pytest.raises(ValueError, match=r"coupée.*5000 tokens"):
        client(FakeMessages(stop_reason="max_tokens")).parse("s", "u", Box, max_tokens=5000)


def test_other_validation_errors_are_not_hidden() -> None:
    with pytest.raises(Exception) as bad:
        Box.model_validate({"title": 3})
    with pytest.raises(type(bad.value)):
        client(FakeMessages(raises=bad.value)).parse("s", "u", Box)


def test_an_explicit_budget_is_sent() -> None:
    messages = FakeMessages()
    client(messages).parse("s", "u", Box, max_tokens=20000)
    assert messages.calls[0]["max_tokens"] == 20000


def test_the_script_budget_is_larger_than_the_default_and_within_the_sdk_limit() -> None:
    llm = Settings().llm
    assert llm.script_max_tokens > llm.max_tokens
    assert llm.script_max_tokens <= 21000  # above, the SDK refuses a request that is not streamed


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
        generator.generate("Sujet", __import__("pathlib").Path("/tmp/x/script.json"))
    assert seen == [Settings().llm.script_max_tokens]


def test_the_script_budget_is_bounded() -> None:
    from pydantic import ValidationError

    from video_pipeline.config import LLMConfig

    with pytest.raises(ValidationError):
        LLMConfig(script_max_tokens=30000)
    assert LLMConfig(script_max_tokens=21000).script_max_tokens == 21000
