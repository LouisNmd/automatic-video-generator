"""What is remembered about each generated image (``visuals/index.json``)."""

from __future__ import annotations

from pydantic import BaseModel, Field

#: How an image was obtained.
GENERATED = "generated"
MANUAL = "manuel"  # dropped in visuals/ by the user
COMPOSED = "composed"  # composed for free from the layer drawings of the 2D engine (#179)


class ImageEntry(BaseModel):
    """One reference image of a character, or the key frame of one scene."""

    #: Everything that decided the image (model, prompt, reference images): a different key means a new image.
    key: str
    #: File name, relative to the visuals folder (``cast/edward.png``, ``scene_03.png``).
    file: str
    kind: str = GENERATED
    sha256: str | None = None
    prompt: str = ""


class VisualsIndex(BaseModel):
    cast: dict[str, ImageEntry] = Field(default_factory=dict)
    scenes: dict[str, ImageEntry] = Field(default_factory=dict)
