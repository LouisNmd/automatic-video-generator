"""The animated clips: which scenes, which model."""

from __future__ import annotations

import contextlib

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from ...core import run_files
from ...core.clip_models import catalog, get_model
from ...core.config import Settings
from ...core.run_state import (
    CLIPS_DIR,
    TIMELINE,
)
from ...core.timeline import Timeline
from ...engines.clips.generator import ClipGenerator, clip_length
from ...workflow.clip_choice import store_scene_choice
from ...workflow.planning import Plan, plan_run
from .. import keys as keystore
from ..context import (
    Api,
    answers,
)
from .settings import SettingsState, merge_settings


class SceneClipChoice(BaseModel):
    """The clip model and duration of one scene. A field the request leaves out is not changed; ``null`` = default."""

    model: str | None = None
    duration: int | None = None


class SceneClipSettings(BaseModel):
    """The choices of the scene after the change, the plan with its cost by scene, and the non-blocking warnings."""

    model: str | None = None
    duration: int | None = None
    #: The seconds that would be asked without a choice (``clip_length``).
    default_duration: int | None = None
    warnings: list[str] = []
    plan: Plan


class ClipSelection(BaseModel):
    """Scenes to animate from now on (``clips/index.json``); None = every scene."""

    scenes: list[int] | None = None


class ClipModelView(BaseModel):
    """One animation model of the catalogue, with whether its key is set."""

    id: str
    label: str
    provider: str
    min_duration: int
    max_duration: int
    price_per_second: float
    pricing_source: str
    pricing_date: str
    #: Name of the key the model needs.
    key: str
    key_set: bool
    #: True for the model used when no model is chosen (``clips.model``).
    default: bool


class DefaultClipModel(BaseModel):
    model: str


CLIP_KEY = "WAVESPEED_API_KEY"


def check_clip_key(settings: Settings, model_id: str | None) -> None:
    """Refuses a paid animation whose provider has no key, before any task is started (French message)."""

    model = get_model(settings, model_id)
    if not keystore.get_key(CLIP_KEY):
        raise HTTPException(422, f"Clé {CLIP_KEY} manquante pour {model.label} : ajoutez-la dans Réglages > Clés.")


def _clip_model_views(settings: Settings) -> list[ClipModelView]:

    status = keystore.key_status()
    return [
        ClipModelView(
            id=model.id,
            label=model.label,
            provider=model.provider,
            min_duration=model.min_duration,
            max_duration=model.max_duration,
            price_per_second=model.price_per_second,
            pricing_source=model.pricing_source,
            pricing_date=model.pricing_date,
            key=CLIP_KEY,
            key_set=status.get(CLIP_KEY, False),
            default=model.id == settings.clips.model,
        )
        for model in catalog(settings).values()
    ]


def register_selection(app: FastAPI, api: Api) -> None:
    @app.put("/api/runs/{run}/clips/selection", response_model=Plan)
    def set_clip_selection(run: str, body: ClipSelection) -> Plan:
        """Store which scenes ``animate`` will pay for. Nothing is paid here: the plan is returned for the cost."""

        run_dir = api.editable(run)
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
            ClipGenerator.set_selection(run_dir / CLIPS_DIR, body.scenes, count)
            return plan_run(run_dir, api.settings(), "animate")
        except ValueError as e:
            raise HTTPException(422, str(e)) from e


def register_scene(app: FastAPI, api: Api) -> None:
    @app.put("/api/runs/{run}/clips/scenes/{index}", response_model=SceneClipSettings)
    def set_scene_clip(run: str, index: int, body: SceneClipChoice) -> SceneClipSettings:
        """Choose the animation model and/or the duration of one scene. Free: nothing is paid before « Animer ».

        The model is never written to ``clips.model`` (only « Utiliser ce modèle par défaut » does that). A clip that
        already exists is kept; « Refaire cette animation » applies the new choice.
        """

        run_dir = api.editable(run)
        settings = api.settings()
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        with answers():
            stored = store_scene_choice(
                run_dir, settings, index, body.model_fields_set, body.model, body.duration, check_clip_key
            )
        model = get_model(settings, stored.scene_models.get(str(index)))
        chosen = stored.scene_durations.get(str(index))
        warnings: list[str] = []
        seconds: float | None = None
        with contextlib.suppress(OSError, ValueError, IndexError):
            seconds = Timeline.load(run_dir / TIMELINE).scenes[index].spoken_duration
        default = clip_length(seconds, settings, model) if seconds is not None else None
        if chosen is not None and seconds is not None and default is not None:
            if chosen < seconds:
                warnings.append(
                    f"scène {index + 1} : clip plus court que la scène ({chosen} s pour {seconds:.1f} s) : "
                    "il sera ralenti ou son dernier plan sera figé."
                )
            if chosen > default:
                extra = (chosen - default) * model.price_per_second
                warnings.append(
                    f"scène {index + 1} : {chosen - default} s de plus que nécessaire "
                    f"(≈ {extra:.2f} $ de surcoût avec {model.label})."
                )
        return SceneClipSettings(
            model=stored.scene_models.get(str(index)),
            duration=chosen,
            default_duration=default,
            warnings=warnings,
            plan=plan_run(run_dir, settings, "animate"),
        )


def register_models(app: FastAPI, api: Api) -> None:
    @app.get("/api/clips/models", response_model=list[ClipModelView])
    def clip_models() -> list[ClipModelView]:
        return _clip_model_views(api.settings())

    @app.put("/api/clips/default-model", response_model=SettingsState)
    def set_default_clip_model(body: DefaultClipModel) -> SettingsState:

        try:
            get_model(api.settings(), body.model)  # refuses an unknown id, with the choices
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return merge_settings({"clips.model": body.model})
