"""Image generation with Gemini (Nano Banana), with reference images for consistent characters.

Gemini 3.1 Flash Image and Nano Banana 2.1 keep up to 4 characters consistent
when their reference images are sent with the prompt. Generated images carry
Google's invisible SynthID watermark.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ....connectors.gemini import GeminiClient
from ....core import costs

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


class GeminiImageGenerator(GeminiClient):
    def generate(self, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        """Generate one 9:16 image for ``prompt`` into ``target``.

        Args:
            references: images sent before the prompt, in order (the prompt
                refers to them as "reference image 1", "2"…).

        Raises:
            ValueError: if GEMINI_API_KEY is missing or Gemini returned no image.
        """
        if not self.available:
            raise ValueError("GEMINI_API_KEY manquant : ajoutez votre clé Google AI Studio dans .env")
        parts: list[dict[str, Any]] = [self._image_part(path) for path in references or []]
        # Added only here, never to the stored prompt nor to the cache key: no image already paid is redrawn (#274).
        parts.append({"text": f"{prompt}\n{ANATOMY_RULE}\n{PORTRAIT_RULE}"})
        data = self._request(parts)
        costs.record_gemini(self.settings, self.model, data, images=self.image_count(data))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.image_bytes(data))
        return target
