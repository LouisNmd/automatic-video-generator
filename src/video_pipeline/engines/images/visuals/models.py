"""What is remembered about each generated image (``visuals/index.json``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer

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
    #: A version the person put back (#507): kept like a dropped image, but said as what it is.
    restored: bool = False

    @model_serializer(mode="wrap")
    def _only_when_restored(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if not self.restored:
            del data["restored"]  # the index of every other image is written as before
        return data


class VisualsIndex(BaseModel):
    cast: dict[str, ImageEntry] = Field(default_factory=dict)
    scenes: dict[str, ImageEntry] = Field(default_factory=dict)
