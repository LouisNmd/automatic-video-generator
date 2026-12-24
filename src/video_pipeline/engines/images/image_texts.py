"""The texts of one scene's drawing: what is sent to Gemini for its plan, and what may be changed there (#391).

One source for the screen, the rewrite and « Prompt envoyé à Gemini »: it follows the prompt functions
(``visuals/prompts.py``, ``layers/prompts.py``), so that the person never edits a text that is not sent. Also the
two files kept beside a run: the French translations (a cache, in no fingerprint) and the proposals not accepted yet.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ...core.config import Settings
from ...core.drawings import LayersIndex
from ...core.files import read_model, write_json_atomic
from ...core.french_texts import TRANSLATIONS, french_of, keep_french, text_hash
from ...core.hashing import sha256_file
from ...core.scene2d_choices import choice_of, resolved_mode
from ...core.script_models import Scene, Script
from ...core.staging import RECIPE_LABELS, Recipe
from .layers.specs import LayerError, planned_recipes, scene_specs
from .visuals.prompts import keyframe_prompt

FieldId = Literal["frame", "image_prompt", "decor", "object"]
__all__ = [
    "PROPOSALS",
    "TRANSLATIONS",
    "Drawing",
    "ImageText",
    "Proposal",
    "ProposedText",
    "drawing",
    "dropped",
    "french_of",
    "keep_french",
    "proposal_of",
    "recipe_of",
    "text_hash",
]

#: Proposals of new texts, by scene, waiting for « Accepter » or « Refuser ».
PROPOSALS = "image_rewrite.json"

LABELS: dict[str, str] = {
    "frame": "Description de cette image",
    "image_prompt": "Prompt de l'image écrit à la main",
    "decor": "Décor",
    "object": "Objet montré",
}


class ImageText(BaseModel):
    id: FieldId
    label: str
    #: The English text, as it is in the script.
    text: str


@dataclass(frozen=True)
class Drawing:
    """What drawing a scene sends, for the plan it has now."""

    #: 2D recipe, or None for a key frame (still image, AI clip).
    recipe: Recipe | None
    fields: list[ImageText]
    prompt: str
    #: Why the plan cannot be drawn, in French.
    problem: str | None
    characters: bool
    camera: bool
    light: bool

    @property
    def plan_label(self) -> str:
        return RECIPE_LABELS[self.recipe] if self.recipe else "Image de la scène"

    @property
    def fingerprint(self) -> str:
        texts = [[field.id, field.text] for field in self.fields]
        return text_hash(json.dumps([self.recipe, texts], ensure_ascii=False))


def recipe_of(visuals_dir: Path, script: Script, index: int) -> Recipe | None:
    """The 2D plan of the scene as the engine would draw it now, or None when it is drawn as a key frame."""
    scene = script.scenes[index]
    if resolved_mode(scene, choice_of(visuals_dir, index)) != "2d" or scene.staging is None:
        return None
    return planned_recipes(script, visuals_dir)[index]


def _fields(scene: Scene, recipe: Recipe | None) -> list[ImageText]:
    written = (scene.image_prompt or "").strip()
    values: list[tuple[FieldId, str]] = [("image_prompt", written) if written else ("frame", scene.shot.frame)]
    if recipe is not None and scene.staging is not None:
        if recipe == "lit_object":
            values.append(("object", scene.staging.object))
        values.append(("decor", scene.staging.decor))
    return [ImageText(id=name, label=LABELS[name], text=text) for name, text in values]


def drawing(settings: Settings, visuals_dir: Path, script: Script, index: int) -> Drawing:
    """Nothing is called and nothing is written."""
    scene = script.scenes[index]
    recipe = recipe_of(visuals_dir, script, index)
    style = settings.visuals.style
    problem = None
    if recipe is None:
        prompt = keyframe_prompt(style, script, scene)
    else:
        try:
            prompt = scene_specs(style, script, index, recipe)[0].prompt
        except LayerError as e:
            prompt, problem = "", str(e)
    written = bool((scene.image_prompt or "").strip())
    lit = recipe in ("lit_character", "lit_object")
    return Drawing(
        recipe=recipe,
        fields=_fields(scene, recipe),
        prompt=prompt,
        problem=problem,
        characters=recipe not in ("living_set", "lit_object"),
        camera=not written,
        # The side of the light of a lit plan is read in the shot, even under a text written by hand.
        light=not written or lit,
    )


def dropped(visuals_dir: Path, script: Script, index: int, recipe: Recipe | None) -> bool:
    """True when the picture of the scene was put there by hand: it stays, whatever the texts become."""
    if recipe is None:
        return False  # the run page already says it for a key frame
    folder = visuals_dir / "layers"
    try:
        index_file = LayersIndex.model_validate_json((folder / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    mine = index_file.scenes.get(str(index))
    for layer_id in mine.layers if mine else []:
        entry = index_file.layers.get(layer_id)
        if entry is None:
            continue
        path = folder / entry.file
        if entry.origin == "manual" or (path.is_file() and entry.sha256 != sha256_file(path)):
            return True
    return False


# ------------------------------------------------------------------ proposals


class ProposedText(BaseModel):
    id: FieldId
    label: str
    before: str
    after: str
    before_fr: str = ""
    after_fr: str = ""


class Proposal(BaseModel):
    instructions: str = ""
    #: The texts it starts from (``Drawing.fingerprint``): accepting is refused once they changed.
    fingerprint: str
    #: Only the texts that change.
    fields: list[ProposedText]


class _Proposals(BaseModel):
    scenes: dict[str, Proposal] = Field(default_factory=dict)


def _proposals(run_dir: Path) -> _Proposals:
    return read_model(run_dir / PROPOSALS, _Proposals) or _Proposals()


def proposal_of(run_dir: Path, index: int) -> Proposal | None:
    return _proposals(run_dir).scenes.get(str(index))


def save_proposal(run_dir: Path, index: int, proposal: Proposal | None) -> None:
    """Store the proposal of a scene; None removes it."""
    data = _proposals(run_dir)
    if proposal is None:
        if data.scenes.pop(str(index), None) is None:
            return
    else:
        data.scenes[str(index)] = proposal
    write_json_atomic(run_dir / PROPOSALS, data.model_dump())
