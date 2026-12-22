"""The proposal of a rewrite asked by the person (#299): ``rewrite.json``. Nothing in the script changes by itself."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

REWRITE = "rewrite.json"


class SceneRewrite(BaseModel):
    #: Scene index, from 0.
    index: int
    before: str
    after: str
    claims: list[str] = Field(default_factory=list)


class Rewrite(BaseModel):
    scenes: list[SceneRewrite] = Field(default_factory=list)
    #: Why the whole proposal was refused (a rule it broke), in French.
    refused: str | None = None

    @classmethod
    def load(cls, path: Path) -> Rewrite | None:
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
