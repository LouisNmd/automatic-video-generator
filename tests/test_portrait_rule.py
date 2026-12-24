"""The anatomy (#268) and portrait (#274) rules are sent with each scene and character prompt, never stored."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.config import Settings, resource_path
from video_pipeline.core.prompt_files import strip_prompt_comments
from video_pipeline.engines.images.visuals.ai_image import ANATOMY_RULE, PORTRAIT_RULE, GeminiImageGenerator

_SENT = f"Un roi.\n{ANATOMY_RULE}\n{PORTRAIT_RULE}"


def test_the_rule_is_added_when_sending_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[list[dict[str, Any]]] = []
    monkeypatch.setattr(GeminiImageGenerator, "_request", lambda self, parts: sent.append(parts) or {})
    monkeypatch.setattr(GeminiImageGenerator, "image_bytes", staticmethod(lambda data: b"png"))
    monkeypatch.setattr("video_pipeline.engines.images.visuals.ai_image.costs.record_gemini", lambda *a, **k: None)
    settings = Settings()
    settings.gemini_api_key = "k"
    GeminiImageGenerator(settings).generate("Un roi.", tmp_path / "a.png")
    assert sent[0][-1]["text"] == _SENT


def test_the_script_prompt_asks_for_a_vertical_composition() -> None:
    sent = strip_prompt_comments(resource_path("prompts/script_system.txt").read_text(encoding="utf-8"))
    assert "plus haute que large (9:16)" in sent
