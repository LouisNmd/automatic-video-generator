"""Image generation with Gemini (Nano Banana), with reference images for consistent characters.

Gemini 3.1 Flash Image and Nano Banana 2.1 keep up to 4 characters consistent
when their reference images are sent with the prompt. Generated images carry
Google's invisible SynthID watermark.
"""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

import requests
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from .. import costs
from ..config import Settings

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _retryable(error: BaseException) -> bool:
    """Network errors, rate limits and server errors are retried; refusals and bad requests are not."""
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return error.response.status_code == 429 or error.response.status_code >= 500
    return isinstance(error, requests.ConnectionError | requests.Timeout)


#: Sent after every key frame and character prompt: without it Gemini sometimes draws the scene on its side, inside a
#: fake phone frame (#274).
PORTRAIT_RULE = (
    "Composition: the picture is a tall vertical portrait (9:16), taller than wide. Draw the scene upright and never "
    "rotated: the ceiling or sky is at the top edge, the floor or ground at the bottom edge, and people stand with "
    "their feet towards the bottom edge. Stack the elements from bottom to top (foreground low, background high) "
    "instead of spreading them left and right. The drawing fills the whole picture edge to edge: no border, no black "
    "bars, no rounded corners, no notch, no phone or screen frame, no film frame, no film strip."
)

#: Sent with the portrait rule, outside the cache key too (#268): Louis's images are not redrawn. Said positively
#: (a negation tends to draw the flaw), and leaving animals and objects their own shape.
ANATOMY_RULE = (
    "Anatomy: each human character has exactly one head, two arms, two legs and two hands with five fingers, each "
    "limb drawn once, with consistent human proportions. Animals and animated objects keep their own natural anatomy."
)


class GeminiImageGenerator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def available(self) -> bool:
        return bool(self.settings.gemini_api_key)

    @property
    def model(self) -> str:
        return self.settings.visuals.model

    def generate(
        self, prompt: str, target: Path, references: list[Path] | None = None, scene_rules: bool = True
    ) -> Path:
        """Generate one 9:16 image for ``prompt`` into ``target``.

        Args:
            scene_rules: False for the layer drawings, whose checks were calibrated without it.
            references: images sent before the prompt, in order (the prompt
                refers to them as "reference image 1", "2"…).

        Raises:
            ValueError: if GEMINI_API_KEY is missing or Gemini returned no image.
        """
        if not self.available:
            raise ValueError("GEMINI_API_KEY manquant : ajoutez votre clé Google AI Studio dans .env")
        parts: list[dict[str, Any]] = [self._image_part(path) for path in references or []]
        # Added only here, never to the stored prompt nor to the cache key: no image already paid is redrawn (#274).
        parts.append({"text": f"{prompt}\n{ANATOMY_RULE}\n{PORTRAIT_RULE}" if scene_rules else prompt})
        data = self._request(parts)
        costs.record_gemini(self.settings, self.model, data, images=self.image_count(data))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.image_bytes(data))
        return target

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
