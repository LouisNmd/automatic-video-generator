"""Routes of the background sound of a scene (ticket #276). Paid actions answer 409 with their plan until confirmed."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ...core import ambience_index, costs
from ...core import run_state as rs
from ...core.config import Settings
from ...core.run_lock import RunLockedError, is_locked
from ...engines.sound import ambience
from ...engines.sound.sfx_generator import FREE_WARNING
from ...workflow.estimates import estimate_sfx
from ...workflow.planning import Plan, plan_ambience
from ..jobs import JobView
from ..run_detail import media
from ..run_views import Media


class SceneAmbience(BaseModel):
    scene: int
    #: What the person typed, and what was sent to ElevenLabs (empty before the first generation).
    text: str = ""
    english: str = ""
    translated: bool = True
    #: Length asked for this scene (seconds), as the voice is now.
    seconds: float
    state: Literal["none", "ready", "short", "removed"] = "none"
    enabled: bool = True
    audio: Media | None = None
    #: Estimated cost of « Générer » (or « Régénérer » once a sound exists) and what this scene already cost.
    estimate_usd: float
    spent_usd: float = 0.0
    warnings: list[str] = Field(default_factory=list)


class AmbienceView(BaseModel):
    #: False without a voice: ``reason`` says it.
    available: bool
    reason: str | None = None
    scenes: list[SceneAmbience] = Field(default_factory=list)
    #: Described scenes without a sound (« Générer les bruitages manquants »).
    missing: list[int] = Field(default_factory=list)
    missing_usd: float = 0.0


class AmbienceRequest(BaseModel):
    text: str | None = None
    confirmed: bool = False


class AmbienceChange(BaseModel):
    text: str | None = None
    enabled: bool | None = None


def register(
    app: FastAPI,
    run_: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings_: Callable[[], Settings],
    start: Callable[[list[str], str, str, Path], JobView],
    needs_confirmation: Callable[[Plan], JSONResponse],
    elevenlabs_key: Callable[[], str],
) -> None:
    def view(run_dir: Path) -> AmbienceView:
        settings = rs.settings_of_run(run_dir, settings_())
        durations = ambience.scene_durations(run_dir)
        if not durations:
            return AmbienceView(available=False, reason=ambience.NO_VOICE)
        index = ambience_index.Index.load(run_dir)
        short = dict(ambience.short_sounds(run_dir))
        spent: dict[Any, float] = {}
        for cost in costs.load_entries(run_dir / "costs.jsonl"):
            if cost.step == "sfx":
                spent[str(cost.scene)] = spent.get(str(cost.scene), 0.0) + cost.usd
        scenes = []
        for i, duration in enumerate(durations):
            entry = index.scenes.get(str(i)) or ambience_index.Entry()
            path = ambience.scene_file(run_dir, entry)
            seconds = ambience.sound_seconds(duration)
            warnings = [short[i]] if i in short else []
            if path is not None and entry.compte == "free":
                warnings.append(FREE_WARNING)
            state: Literal["none", "ready", "short", "removed"] = "none"
            if path is not None:
                state = "short" if i in short else "ready"
            elif ambience.removed(run_dir, i):
                state = "removed"
            scenes.append(
                SceneAmbience(
                    scene=i,
                    text=entry.texte,
                    english=entry.anglais if path is not None else "",
                    translated=entry.traduit,
                    seconds=seconds,
                    state=state,
                    enabled=entry.actif,
                    audio=media(run_dir, path) if path is not None else None,
                    estimate_usd=estimate_sfx(settings, seconds).usd_high,
                    spent_usd=round(spent.get(str(i), 0.0), 4),
                    warnings=warnings,
                )
            )
        missing = ambience.missing_scenes(run_dir)
        missing = [i for i in missing if i < len(durations)]
        total = sum(scenes[i].estimate_usd for i in missing)
        return AmbienceView(available=True, scenes=scenes, missing=missing, missing_usd=round(total, 4))

    def launch(run: str, scenes: list[int], text: str | None, force: bool, confirmed: bool) -> Response | JobView:
        run_dir = editable(run)
        settings = rs.settings_of_run(run_dir, settings_())
        try:
            tasks = [ambience.task_for(run_dir, settings, i, text, force) for i in scenes]
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(task.generate for task in tasks) and not elevenlabs_key():
            raise HTTPException(422, "Saisissez d'abord votre clé ElevenLabs (Réglages › Clés API).")
        plan = plan_ambience(settings, tasks)
        if plan.paid and not confirmed:
            return needs_confirmation(plan)
        args = ["ambience", str(run_dir)]
        if len(tasks) == 1:
            args += ["--scene", str(tasks[0].scene)]
            # « --text=… »: a description that starts with a dash is still a value.
            args += [f"--text={tasks[0].text}"] + (["--regenerate"] if force else [])
            label = f"Bruitage de la scène {tasks[0].scene + 1}"
        else:
            args.append("--missing")
            label = "Bruitages manquants"
        return start(args, label, run, run_dir)

    def change(run: str, index: int, body: AmbienceChange | None) -> AmbienceView:
        run_dir = editable(run)
        count = len(ambience.scene_durations(run_dir))
        if not count:
            raise HTTPException(422, ambience.NO_VOICE)
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        if is_locked(run_dir):
            raise HTTPException(409, "Ce run est déjà en cours de traitement : attendez la fin de la tâche en cours.")
        try:
            if body is None:
                ambience.remove(run_dir, index)
            else:
                ambience.update(run_dir, index, body.text, body.enabled)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return view(run_dir)

    @app.get("/api/runs/{run}/ambience", response_model=AmbienceView)
    def get_ambience(run: str) -> AmbienceView:
        return view(run_(run))

    @app.post("/api/runs/{run}/scenes/{index}/ambience", response_model=JobView)
    def generate(run: str, index: int, body: AmbienceRequest) -> Response | JobView:
        return launch(run, [index], body.text, False, body.confirmed)

    @app.post("/api/runs/{run}/scenes/{index}/ambience/regenerate", response_model=JobView)
    def regenerate(run: str, index: int, body: AmbienceRequest) -> Response | JobView:
        return launch(run, [index], body.text, True, body.confirmed)

    @app.post("/api/runs/{run}/ambience/generate-missing", response_model=JobView)
    def generate_missing(run: str, body: AmbienceRequest) -> Response | JobView:
        missing = ambience.missing_scenes(run_(run))
        if not missing:
            raise HTTPException(422, "Aucun bruitage manquant.")
        return launch(run, missing, None, False, body.confirmed)

    @app.put("/api/runs/{run}/scenes/{index}/ambience", response_model=AmbienceView)
    def set_ambience(run: str, index: int, body: AmbienceChange) -> AmbienceView:
        return change(run, index, body)

    @app.delete("/api/runs/{run}/scenes/{index}/ambience", response_model=AmbienceView)
    def delete_ambience(run: str, index: int) -> AmbienceView:
        return change(run, index, None)
