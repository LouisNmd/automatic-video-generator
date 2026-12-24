"""Gemini's ``generateContent`` for one picture: the request, its retries and what the answer holds."""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

import requests
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from ..core.config import Settings

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _retryable(error: BaseException) -> bool:
    """Network errors, rate limits and server errors are retried; refusals and bad requests are not."""
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return error.response.status_code == 429 or error.response.status_code >= 500
    return isinstance(error, requests.ConnectionError | requests.Timeout)


class GeminiClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def available(self) -> bool:
        return bool(self.settings.gemini_api_key)

    @property
    def model(self) -> str:
        return self.settings.visuals.model

    @staticmethod
    def _image_part(path: Path) -> dict[str, Any]:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        return {"inline_data": {"mime_type": mime, "data": base64.b64encode(path.read_bytes()).decode("ascii")}}

    @retry(
        retry=retry_if_exception(_retryable),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True,
    )
    def _request(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        image_config = {"aspectRatio": "9:16"}
        if self.settings.visuals.image_size:
            image_config["imageSize"] = self.settings.visuals.image_size
        resp = requests.post(
            API_URL.format(model=self.model),
            headers={"x-goog-api-key": self.settings.gemini_api_key, "Content-Type": "application/json"},
            json={
                "contents": [{"parts": parts}],
                "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": image_config},
            },
            timeout=180,
        )
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result

    @staticmethod
    def image_count(data: dict[str, Any]) -> int:
        """Images in a ``generateContent`` answer (each one is billed)."""
        return sum(
            1
            for candidate in data.get("candidates", [])
            for part in (candidate.get("content") or {}).get("parts", [])
            if (part.get("inlineData") or part.get("inline_data") or {}).get("data")
        )

    @staticmethod
    def image_bytes(data: dict[str, Any]) -> bytes:
        """Extract the first image of a ``generateContent`` answer.

        Raises:
            ValueError: if the answer holds no image (refusal, safety filter…).
        """
        for candidate in data.get("candidates", []):
            for part in (candidate.get("content") or {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        reason = (data.get("candidates") or [{}])[0].get("finishReason") or data.get("promptFeedback")
        raise ValueError(f"aucune image générée ({reason})")
