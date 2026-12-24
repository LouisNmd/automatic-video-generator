"""One scene: motion, texts of its drawing, preview."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from ...core import run_files
from ...core.config import Settings
from ...core.run_files import load_script
from ...core.run_state import (
    VISUALS_DIR,
)
from ...core.run_state import settings_of_run as rs_settings
from ...core.script_models import Script
from ...engines.images import image_texts
from ...engines.images.image_rewriter import MAX_INSTRUCTIONS as MAX_IMAGE_INSTRUCTIONS
from ...engines.images.visuals.prompts import common_prompt
from ...engines.script.motion_writer import MAX_HINT_CHARS
from ...workflow import editing
from ...workflow.estimates import (
    estimate_image_rewrite,
    estimate_image_translation,
    estimate_motion,
)
from ...workflow.planning import Plan
from ..context import (
    Api,
    ScriptSaved,
)
from ..jobs import JobView


class ImageTextRequest(BaseModel):
    """Texts of one scene's drawing (#391). Paid, so confirmed."""

    action: Literal["rewrite", "to_french", "from_french"]
    instructions: str | None = None
    #: French texts edited by the person, by field identifier.
    french: dict[str, str] = Field(default_factory=dict)
    confirmed: bool = False


class MotionRequest(BaseModel):
    """Rewrites the motion of one scene with Claude. The result is a proposal: nothing is saved until the texts are."""

    hint: str | None = Field(default=None, max_length=MAX_HINT_CHARS)
    confirmed: bool = False


class ImageTextView(image_texts.ImageText):
    #: Its French translation, when one was asked for and the English has not changed since.
    french: str | None = None


class ScenePrompt(BaseModel):
    #: The texts of this scene that are sent for its plan and may be changed here (#391), in the order sent.
    fields: list[ImageTextView] = Field(default_factory=list)
    plan_label: str = ""
    #: Whether the characters, the camera framing and the light of the shot are part of what is sent.
    sends_characters: bool = True
    sends_camera: bool = True
    sends_light: bool = True
    #: The drawing of this 2D scene was dropped by hand: it stays.
    dropped: bool = False
    proposal: image_texts.Proposal | None = None
    #: The proposal was made for texts that have changed since.
    proposal_outdated: bool = False
    #: Style, palette, era and place: shared by every image of the video.
    common: str
    #: The whole text sent to Gemini to draw the scene, for its plan.
    prompt: str
    note: str | None = None


def register_motion(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/scenes/{index}/motion", response_model=JobView)
    def rewrite_motion(run: str, index: int, body: MotionRequest) -> Response | JobView:
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        if not 0 <= index < len(run_files.read_script(run_dir).get("scenes") or []):
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        plan = Plan(action="motion")
        plan.add("motion", f"Mouvement de la scène {index + 1} (Claude)", estimate_motion(settings, 1), count=1)
        if not body.confirmed:
            return api.needs_confirmation(plan)
        args = ["regenerate", str(run_dir), "motion", "--scene", str(index), "--propose"]
        hint = " ".join((body.hint or "").split())
        if hint:
            args.append(f"--hint={hint}")
        return api.start(args, f"Réécrire le mouvement (scène {index + 1})", run, run_dir)


def register_image_text(app: FastAPI, api: Api) -> None:
    def _drawing(run_dir: Path, index: int) -> tuple[Settings, Script, image_texts.Drawing]:
        settings = rs_settings(run_dir, api.settings())
        try:
            script = load_script(run_files.read_script(run_dir))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < len(script.scenes):
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        return settings, script, image_texts.drawing(settings, run_dir / VISUALS_DIR, script, index)

    @app.get("/api/runs/{run}/scenes/{index}/prompt", response_model=ScenePrompt)
    def scene_prompt(run: str, index: int) -> ScenePrompt:
        """What drawing the scene would send now (#293, #391). Free: nothing is called."""
        run_dir = api.run_dir(run)
        settings, script, plan = _drawing(run_dir, index)
        proposal = image_texts.proposal_of(run_dir, index)
        return ScenePrompt(
            common=common_prompt(settings.visuals.style, script),
            prompt=plan.prompt,
            note=plan.problem,
            plan_label=plan.plan_label,
            fields=[
                ImageTextView(**field.model_dump(), french=image_texts.french_of(run_dir, field.text))
                for field in plan.fields
            ],
            sends_characters=plan.characters,
            sends_camera=plan.camera,
            sends_light=plan.light,
            dropped=image_texts.dropped(run_dir / VISUALS_DIR, script, index, plan.recipe),
            proposal=proposal,
            proposal_outdated=proposal is not None and proposal.fingerprint != plan.fingerprint,
        )

    @app.post("/api/runs/{run}/scenes/{index}/image-text", response_model=JobView)
    def ask_image_text(run: str, index: int, body: ImageTextRequest) -> Response | JobView:
        """Rewrite, translate to French or from French (#391). Paid, so confirmed; nothing is applied."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings, _script, plan = _drawing(run_dir, index)
        number = index + 1
        args = ["regenerate", str(run_dir), "image-text", "--scene", str(index)]
        instructions = " ".join(body.instructions.split()) if body.instructions is not None else None
        if body.action == "rewrite":
            if not instructions:
                raise HTTPException(422, "Écrivez une consigne de réécriture.")
            if len(instructions) > MAX_IMAGE_INSTRUCTIONS:
                raise HTTPException(422, f"La consigne fait plus de {MAX_IMAGE_INSTRUCTIONS} caractères.")
            label, estimate = "Réécrire la description", estimate_image_rewrite(settings)
            args.append(f"--hint={instructions}")
        else:
            estimate = estimate_image_translation(settings)
            label = "Voir en français" if body.action == "to_french" else "Traduire en anglais"
            if body.action == "from_french":
                known = {field.id for field in plan.fields}
                french = {name: text.strip() for name, text in body.french.items()}
                if not french or set(french) - known or not all(french.values()):
                    raise HTTPException(422, "Modifiez un des textes français affichés, sans le vider.")
                args += [f"--french={name}={text}" for name, text in french.items()]
        charge = Plan(action="image-text")
        charge.add("image-text", f"{label} (scène {number}, Claude)", estimate, count=1)
        if not body.confirmed:
            return api.needs_confirmation(charge)
        return api.start(args, f"{label} (scène {number})", run, run_dir)

    @app.post("/api/runs/{run}/scenes/{index}/image-text/accept", response_model=ScriptSaved)
    def accept_image_text(run: str, index: int) -> ScriptSaved:
        """Write the proposed texts in the script. Free: nothing is drawn again."""
        run_dir = api.editable(run)
        settings, _script, plan = _drawing(run_dir, index)
        proposal = image_texts.proposal_of(run_dir, index)
        if proposal is None:
            raise HTTPException(422, "Aucune proposition pour cette scène.")
        if proposal.fingerprint != plan.fingerprint:
            raise HTTPException(
                409, "Les textes ont changé depuis cette proposition : redemandez-la. Rien n'est enregistré."
            )
        change: dict[str, Any] = {"index": index}
        for proposed in proposal.fields:
            if proposed.id == "frame":
                change["shot"] = {"frame": proposed.after}
            else:
                change[proposed.id] = proposed.after
        try:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, editing.ScriptPatch(scenes=[editing.ScenePatch(**change)]))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        saved = api.save_edited(run_dir, settings, before, raw)
        image_texts.keep_french(run_dir, {new.after: new.after_fr for new in proposal.fields})
        image_texts.save_proposal(run_dir, index, None)
        return saved

    @app.delete("/api/runs/{run}/scenes/{index}/image-text", status_code=204)
    def reject_image_text(run: str, index: int) -> None:
        image_texts.save_proposal(api.editable(run), index, None)


def register_preview(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/scenes/{index}/preview", response_model=JobView)
    def preview_scene(run: str, index: int) -> JobView:
        """Render one scene alone (image or clip, camera, effects and voice; no music). Free.

        A task of the worker, under ``run.lock``: when the run is busy, 409 at once, nothing waits.
        """
        run_dir = api.editable(run)
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        api.busy(run, run_dir)
        return api.start(["preview", str(run_dir), str(index)], f"Aperçu de la scène {index + 1}", run, run_dir)
