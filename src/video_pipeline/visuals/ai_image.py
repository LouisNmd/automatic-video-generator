"""Generated image, the last resort when no archive matches a scene (Gemini API).

Generated images carry Google's invisible SynthID watermark, and a visible
label ("Illustration générée par IA") is added so viewers are not misled.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config import Settings, project_path
from ..script_models import VisualPlan
from .images import add_label

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def build_prompt(plan: VisualPlan) -> str:
    era = f", {plan.era}" if plan.era else ""
    return (
        f"Realistic photograph in the style of an authentic historical archive image{era}. "
        f"{plan.description.rstrip('.')}. "
        "Vertical composition. Historically accurate clothing, objects and architecture for the period. "
        "No text, no captions, no logos, no watermark, nothing modern. "
        "Do not show the face of any real, identifiable person: show people from behind, in silhouette or out of "
        "focus, or focus on the places and objects."
    )


class GeminiImageGenerator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def available(self) -> bool:
        return self.settings.visuals.ai.enabled and bool(self.settings.gemini_api_key)

    @property
    def model(self) -> str:
        return self.settings.visuals.ai.model

    def generate(self, plan: VisualPlan, target: Path) -> Path:
        """Generate an image for ``plan`` into ``target`` (PNG), labelled as generated."""
        raw = target.with_name(target.stem + ".raw.png")
        raw.write_bytes(self._request(build_prompt(plan)))
        label = self.settings.visuals.ai.label
        if label:
            add_label(raw, target, label, project_path(self.settings.captions.fonts_dir))
            raw.unlink()
        else:
            raw.replace(target)
        return target

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
    def _request(self, prompt: str) -> bytes:
        resp = requests.post(
            API_URL.format(model=self.model),
            headers={"x-goog-api-key": self.settings.gemini_api_key, "Content-Type": "application/json"},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}},
            },
            timeout=120,
        )
        resp.raise_for_status()
        return self.image_bytes(resp.json())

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
