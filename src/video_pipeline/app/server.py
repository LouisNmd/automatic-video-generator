"""Local API of the app (FastAPI), bound to 127.0.0.1 on a random port.

Security: only the app's own window may call it.

- A random token is required on every request (``/api/health`` excepted): the
  window opens ``/?token=…``, which sets an ``HttpOnly``, ``SameSite=Strict``
  cookie and redirects; later requests carry the cookie (or the
  ``X-Video-Gen-Token`` header, for scripts and tests).
- The ``Host`` header must be ``127.0.0.1`` or ``localhost`` (blocks DNS rebinding).
- A request that changes something and comes from another origin is refused.
- No CORS headers: another web page cannot read any answer.

Paths sent by the front are never used as such: runs are named by their
folder name, files are resolved inside their run folder.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import subprocess
import sys
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..connectors import elevenlabs
from ..connectors.ffmpeg import probe_duration
from ..core import costs as costing
from ..core import cover_data, run_files, task_log
from ..core.assembly_options import AssemblyOptions
from ..core.config import Settings, check_duration, resource_path
from ..core.files import expand
from ..core.local_models import models_available
from ..core.redact import redact
from ..core.run_files import load_script
from ..core.run_lock import RunLockedError, run_lock
from ..core.run_state import CLIPS_DIR, FINAL, REVIEW, TIMELINE, VISUALS_DIR, RunState, check_angle, check_brief
from ..core.run_state import settings_of_run as rs_settings
from ..core.script_models import Script, Shot, Staging
from ..core.timeline import Timeline
from ..engines.images import image_texts
from ..engines.images.image_rewriter import MAX_INSTRUCTIONS as MAX_IMAGE_INSTRUCTIONS
from ..engines.images.visuals import history as image_history
from ..engines.images.visuals.prompts import common_prompt
from ..engines.montage.effects import limit_flashes, scene_starts
from ..engines.montage.transitions import limit_transitions, suggestions
from ..engines.publishing import cover
from ..engines.publishing.cover import COVER
from ..engines.publishing.kit import allowed_to_open
from ..engines.publishing.marks import mark_published, unmark_published
from ..engines.script import scene_structure
from ..engines.script.motion_writer import MAX_HINT_CHARS
from ..engines.script.script_review import ReviewRecord, texts_hash
from ..engines.script.script_rewrite import MAX_INSTRUCTIONS, REWRITE, Rewrite, apply_rewrite
from ..engines.sound.music import (
    MINE,
    MINE_MOOD,
    list_user_music,
    load_catalog,
    resolve_music,
    track_duration,
    track_path,
    user_music,
    user_track,
)
from ..engines.themes.theme_suggester import SuggestedThemes, load_themes
from ..engines.voice import silent_voice
from ..workflow import editing
from ..workflow.planning import Plan, plan_new_video, plan_redraw, plan_run, plan_stage
from ..workflow.scene_actions import reopen_part, validate_part, validate_scene
from ..workflow.scene_validation import PARTS, ScenePartState, scene_states
from ..workflow.validation import (
    LABELS,
    MANUAL_START,
    VALIDATABLE,
    StageState,
    for_screen,
    job_args,
    next_stage,
    revalidate_after_edit,
    screen_label,
    stage_states,
    validate_stage,
)
from . import (
    ambience_api,
    archive_api,
    balances_api,
    engine2d_api,
    hook_api,
    models_api,
    self_update,
    shots_api,
    store,
    titles_api,
    update_api,
)
from . import keys as keystore
from .bug_report import build_report
from .clipboard import copy_to_clipboard
from .costs_report import CostsReport, MonthlyCosts, monthly, report, to_csv
from .health import Check, installation_report
from .jobs import Job, JobRegistry, JobView, RunBusyError, task_record, worker_env
from .models_download import ModelDownloader
from .publication import PublishKit, preview
from .run_detail import RunDetail, build_detail, watch_run
from .runs import RunSummary, list_runs, run_folder
from .settings_form import SettingsForm, build_form

TOKEN_COOKIE = "vg_token"
TOKEN_HEADER = "X-Video-Gen-Token"
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@dataclass
class AppContext:
    """What the server needs from the process that hosts it (the window, or a test)."""

    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    #: Opens the native folder picker; None when there is no window (browser mode, tests).
    pick_folder: Callable[[str | None], str | None] | None = None
    #: What the update needs from macOS; None = the real one (replaced in the tests).
    update_system: self_update.System | None = None
    #: Shows a folder in the Finder.
    reveal: Callable[[Path], None] | None = None
    #: Front build to serve (``frontend/dist``).
    frontend: Path = field(default_factory=lambda: resource_path("frontend/dist"))
    #: Engine tasks (worker subprocesses) started by this app.
    jobs: JobRegistry = field(default_factory=lambda: JobRegistry(env=lambda: worker_env(require_workdir())))


# ----------------------------------------------------------------------------- models


class AppInfo(BaseModel):
    version: str
    workdir: str | None
    default_workdir: str
    settings_file: str
    can_pick_folder: bool


class WorkdirRequest(BaseModel):
    path: str


class PickFolderRequest(BaseModel):
    #: Folder where the picker opens (a typed path, ``~`` accepted); None = the home folder.
    start: str | None = None


class FolderStateView(BaseModel):
    defined: bool = False
    exists: bool = False
    count: int = 0
    message: str = ""


class FoldersView(BaseModel):
    music: FolderStateView


def folders_view(settings: Settings) -> FoldersView:
    """The state of the music folder of the settings, read now (an external disk may have been unplugged)."""
    tracks, note = list_user_music(settings)
    music = FolderStateView()
    if settings.assembler.music_folder.strip():
        if tracks:
            music = FolderStateView(
                defined=True, exists=True, count=len(tracks), message=note or f"{len(tracks)} musique(s) trouvée(s)."
            )
        else:
            # An unreadable or missing folder explains itself; a readable but empty one says what it needs.
            missing = note.startswith(("Dossier", "L'app")) if note else False
            music = FolderStateView(
                defined=True,
                exists=not missing,
                message=note or "Aucune musique trouvée (formats : mp3, m4a, wav, flac, ogg ; sous-dossiers ignorés).",
            )
    return FoldersView(music=music)


class PickedFolder(BaseModel):
    path: str | None


class OpenRequest(BaseModel):
    #: A run folder name, or None for the working folder itself.
    run: str | None = None


class KeychainState(BaseModel):
    #: Show the message before macOS asks for the password.
    notice: bool = False
    #: Old entries asked one by one, for the last time (0 = one question).
    old_entries: int = 0
    error: str | None = None


class KeyState(BaseModel):
    name: str
    label: str
    purpose: str
    url: str
    set: bool


class KeyValue(BaseModel):
    value: str


class SettingsPayload(BaseModel):
    values: dict[str, Any]


class SettingsState(BaseModel):
    values: dict[str, Any]
    file: str


class Health(BaseModel):
    ok: bool
    version: str


class NewVideo(BaseModel):
    topic: str
    #: Duration aimed at [min, max] in seconds (20-90); None = the settings' one.
    duration: list[int] | None = None
    #: Angle or context for the script (optional).
    brief: str = ""
    #: Working name, angle, context and emotion of the video (#438), all optional.
    title: str = ""
    angle: str = ""
    context: str = ""
    emotion: Literal["", "awe", "surprise", "tension"] = ""
    confirmed: bool = False


class SuggestRequest(BaseModel):
    count: int = 8
    seed: str | None = None
    confirmed: bool = False


class RunAction(BaseModel):
    """A task on a run. Paid actions need ``confirmed`` (the front shows the plan and its cost first)."""

    action: Literal["resume", "regenerate", "animate", "assemble"]
    step: Literal["script", "factcheck", "voice", "visuals", "captions", "clips"] | None = None
    scenes: list[int] | None = None
    accept_factcheck: bool = False
    #: New duration [min, max] of a rewritten script (step script only); kept in the video's manifest.
    duration: list[int] | None = None
    #: Animation model of the clips (``clip_models``); None = the default one. Only for animate and clips.
    model: str | None = None
    confirmed: bool = False


class StageValidate(BaseModel):
    """Validate a stage. ``continue`` also starts the next stage (paid ones need ``confirmed`` first).

    The app never sends ``continue`` any more (#292): « Valider » starts nothing, « Lancer » is a separate action.
    The field stays for agents and tests, with the same behaviour.
    """

    model_config = ConfigDict(populate_by_name=True)

    continue_: bool = Field(default=False, alias="continue")
    #: Keep the text although the fact-check found false claims (the person confirms it is right).
    accept_factcheck: bool = False
    #: Animation model when the next stage is the animation.
    model: str | None = None
    confirmed: bool = False


class StageRun(BaseModel):
    """Make (or make again) one stage. Paid ones need ``confirmed``."""

    model: str | None = None
    confirmed: bool = False


class SceneStatesResult(BaseModel):
    """The parts of every scene after a validation or a reopening, and the stages they feed."""

    scenes: list[dict[str, ScenePartState]]
    stages: list[StageState]


class SceneValidated(SceneStatesResult):
    """The answer of the one-gesture validation of a scene: the states and the scene to open next."""

    #: The next scene to validate (0-based): the first after this one, else the first left, else None.
    next_scene: int | None = None


class StageResult(BaseModel):
    stages: list[StageState]
    #: The task started for the next stage, if any.
    job: JobView | None = None


class ReviewRequest(BaseModel):
    """Reads the script as a viewer would (one Claude call). Paid, so confirmed like every paid action."""

    confirmed: bool = False


class RewriteRequest(BaseModel):
    """Ask Claude to rewrite (#299, #360). Paid, so confirmed."""

    confirmed: bool = False
    instructions: str = ""
    #: Also fix the points of the last reading, when there are some.
    include_points: bool = True


class RewriteAccept(BaseModel):
    """Accept the proposal of one scene, with the scenes it goes with."""

    scene: int
    #: « La prononciation ne change pas » : the voice is kept (#302).
    silent_voice: bool = False


class RedrawCharacter(BaseModel):
    """Redraw a character's reference image (paid: ``confirmed`` after the plan)."""

    confirmed: bool = False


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


class AssemblyView(BaseModel):
    """The choices of the Montage stage for a video, and what they start from."""

    #: Scenes (0-based) that open with a white flash; empty by default.
    flash_scenes: list[int] = []
    #: Scenes (0-based) that slide in over the one before (#306), and the cuts proposed for it (change of part).
    transition_scenes: list[int] = []
    transition_suggestions: list[int] = []
    #: Music of this video: None = the default one, ``"none"`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: What plays when this video does not choose (``"none"`` or a track id), to highlight it in the list.
    music_default: str = "none"
    #: The first scene of the turn: the one proposed for the flash.
    turn_scene: int | None = None
    scenes: int = 0
    #: Camera move chosen by scene (``in``, ``out``, ``left``, ``right``, ``none``); None = automatic everywhere.
    camera_moves: dict[int, str] | None = None
    #: The move each scene really gets (chosen or automatic); ``none`` for a scene that has a clip (no Ken Burns).
    camera_effective: list[str] = []
    #: Depth chosen by 2D scene (``soft``, ``strong``, ``flat``); None = the general setting everywhere (#422).
    depth_choices: dict[int, str] | None = None
    #: The general setting, and whether the two models are there (without it every scene is flat).
    depth_default: str = "soft"
    depth_available: bool = False
    #: French warnings about the choices (e.g. flashes removed to stay under 3 per second).
    warnings: list[str] = []


class AssemblyChoice(BaseModel):
    flash_scenes: list[int] = []
    #: Absent = left as it is; ``null`` or ``[]`` = no transition.
    transition_scenes: list[int] | None = None
    #: Absent = the music choice is left as it is.
    music: str | None = None
    #: Absent = left as it is; ``null`` or ``{}`` = back to automatic; else the move of each scene named (#161).
    camera_moves: dict[int, str] | None = None
    #: Absent = left as it is; ``null`` or ``{}`` = the general setting; else the depth of each scene named (#422).
    depth_choices: dict[int, str] | None = None


class MusicView(BaseModel):
    """One track of the music list (no file path: the app plays it through ``listen_url``)."""

    id: str
    title: str
    artist: str = ""
    mood: str
    duration: float
    license: str = ""
    listen_url: str
    #: The user's music of the folder: shown under « Ma musique », without credit.
    personal: bool = False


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


class RestoreImage(BaseModel):
    version: str


class ImageRestored(BaseModel):
    plan: Plan
    #: 0-based scenes that will be redrawn at the next resume (a character's reference changed); empty for a scene.
    redrawn_scenes: list[int] = Field(default_factory=list)


def _megabytes(size: int) -> str:
    """``1,5`` for 1.5 million bytes: one decimal, a French comma (the front shows what the server wrote)."""
    return f"{size / 1_000_000:.1f}".replace(".", ",")


class HistoryCleared(BaseModel):
    """What was deleted for good from the history of the images (#256)."""

    cleared: image_history.Cleared
    usage: image_history.Usage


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


def _check_clip_key(settings: Settings, model_id: str | None) -> None:
    """Refuses a paid animation whose provider has no key, before any task is started (French message)."""
    from ..core.clip_models import get_model

    model = get_model(settings, model_id)
    if not keystore.get_key(CLIP_KEY):
        raise HTTPException(422, f"Clé {CLIP_KEY} manquante pour {model.label} : ajoutez-la dans Réglages > Clés.")


def _clip_model_views(settings: Settings) -> list[ClipModelView]:
    from ..core.clip_models import catalog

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


class PublishedMark(BaseModel):
    """« Marquer comme publiée »: the optional link of the publication (checked against the platform's domain)."""

    url: str = ""


class CoverChoice(BaseModel):
    """The choices of the thumbnail, all of them (``None`` = automatic, or the text of the titles)."""

    scene: int | None = None
    style: Literal["A", "B", "C"] | None = None
    text: str | None = Field(default=None, max_length=80)
    strong_line: int | None = Field(default=None, ge=-1, le=2)
    outline: bool = True


class CoverResult(BaseModel):
    kit: PublishKit
    #: The task preparing the background, when it was not already made.
    job: JobView | None = None


class ClipboardText(BaseModel):
    text: str = Field(max_length=20000)


class OpenUrl(BaseModel):
    url: str = Field(max_length=2000)
    #: The run whose recorded publication links may be opened too.
    run: str | None = None


class RevealRequest(BaseModel):
    file: Literal["final", "cover"] = "final"


class Done(BaseModel):
    ok: bool = True
    #: What the app does itself (the page of the platform, the Finder, the clipboard) cannot happen outside macOS:
    #: the front then falls back to the browser's own way, or shows ``detail``.
    done: bool = True
    detail: str = ""


class BugReportRequest(BaseModel):
    #: The scene shown (0-based).
    scene: int | None = None
    note: str = Field(default="", max_length=4000)


class BugReportView(BaseModel):
    title: str
    text: str
    omitted: list[str]
    size: int


class VoiceInfo(BaseModel):
    voice_id: str
    public_owner_id: str = ""
    name: str = ""
    accent: str | None = None
    age: str | None = None
    gender: str | None = None
    use_case: str | None = None
    descriptive: str | None = None
    description: str = ""
    preview_url: str | None = None
    free_users_allowed: bool | None = None


class AddVoice(BaseModel):
    public_owner_id: str
    voice_id: str


class VoiceTest(BaseModel):
    voice_id: str
    text: str | None = None
    confirmed: bool = False


class MusicGenerate(BaseModel):
    prompt: str
    #: Seconds of the music, 15 to 90 (a video lasts 20 to 90 s; the montage loops a shorter music).
    seconds: int = Field(ge=15, le=90)
    model: str | None = None
    confirmed: bool = False


class MusicKeep(BaseModel):
    sample: str
    title: str


class MusicRemove(BaseModel):
    name: str


class GeneratedMusicView(BaseModel):
    id: str
    name: str
    title: str
    seconds: float
    prompt: str = ""
    listen_url: str


class MusicLibrary(BaseModel):
    """The musics generated and kept, and what the page needs to generate more."""

    #: Where the musics are kept; empty when no folder is set yet (the app then creates ``create_folder``).
    folder: str
    #: Folder the app creates and writes in the settings at the first « Garder » when ``folder`` is empty.
    create_folder: str = ""
    musics: list[GeneratedMusicView]
    #: Subscription tier of the ElevenLabs account, empty when it could not be read.
    tier: str = ""
    #: The account is free: Eleven Music is not offered by API (the page says so instead of failing).
    unavailable: str = ""
    licence: str
    prompts: dict[str, str]
    default_seconds: int
    min_seconds: int
    max_seconds: int
    model: str
    models: list[str]


class VoiceChoice(BaseModel):
    voice_id: str


class FactcheckFix(BaseModel):
    """The correction of a contested scene: its spoken text and the claims to check again."""

    text: str
    claims: list[str]
    #: The person ticked « ne change pas la prononciation » (#302).
    silent_voice: bool | None = None


class FactcheckFixed(BaseModel):
    check: editing.ScriptCheck
    stages: list[StageState]
    #: What checking the modified scenes again costs (nothing is paid here).
    plan: Plan
    #: French warnings (e.g. the text changed but not the claims).
    warnings: list[str] = Field(default_factory=list)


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


class NewScene(BaseModel):
    index: int
    beat: str


class MoveScene(BaseModel):
    direction: scene_structure.Direction


class ScenePlanBody(BaseModel):
    shot: Shot
    staging: Staging | None = None


class Restructured(BaseModel):
    """What a structure change left behind (#300): the stages, and what the person should know."""

    stages: list[StageState]
    warnings: list[str] = Field(default_factory=list)


class ScriptSaved(BaseModel):
    check: editing.ScriptCheck
    #: What the next "Reprendre" will redo, and its cost.
    plan: Plan
    #: The clips the next "Animer" would make (scenes whose prompt or shot changed); nothing is paid here.
    clip_plan: Plan | None = None


STEP_LABELS = {
    "script": "Nouveau script",
    "factcheck": "Revérifier les faits",
    "voice": "Refaire la voix",
    "visuals": "Refaire les images",
    "captions": "Refaire les sous-titres",
    "clips": "Refaire les clips",
}


def action_label(body: RunAction) -> str:
    if body.action == "regenerate":
        label = STEP_LABELS[body.step or "visuals"]
        if body.scenes:
            label += f" (scène{'s' if len(body.scenes) > 1 else ''} {', '.join(map(str, sorted(body.scenes)))})"
        return label
    label = {"resume": "Reprendre", "animate": "Animer", "assemble": "Assembler"}[body.action]
    return label + (" en maintenant le texte" if body.accept_factcheck else "")


def _checked_duration(duration: list[int] | None) -> tuple[int, int] | None:
    """A duration of the request, checked with the bounds of the engine (422 with its French message)."""
    if duration is None:
        return None
    if len(duration) != 2:
        raise HTTPException(422, "La durée visée se donne en deux nombres : minimum et maximum, en secondes.")
    try:
        return check_duration(duration[0], duration[1])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def action_args(body: RunAction, run_dir: Path) -> list[str]:
    if body.model and not (body.action == "animate" or (body.action == "regenerate" and body.step == "clips")):
        raise HTTPException(422, "Le modèle d'animation ne s'applique qu'aux clips")
    duration = _checked_duration(body.duration)
    if duration is not None and not (body.action == "regenerate" and body.step == "script"):
        raise HTTPException(422, "Une durée ne s'applique qu'à un nouveau script")
    if body.action == "regenerate":
        if body.step is None:
            raise HTTPException(422, "Indiquez l'étape à refaire")
        if body.step == "script" and body.scenes:
            raise HTTPException(422, "Le script est toujours refait en entier")
        args = ["regenerate", str(run_dir), body.step]
        if duration is not None:
            args += ["--duration", f"{duration[0]}-{duration[1]}"]
        for scene in sorted(set(body.scenes or [])):
            args += ["--scene", str(scene)]
        return args + (["--model", body.model] if body.model else [])
    args = [body.action, str(run_dir)]
    args += ["--accept-factcheck"] if body.accept_factcheck else []
    return args + (["--model", body.model] if body.model and body.action == "animate" else [])


# ----------------------------------------------------------------------------- helpers


def current_workdir() -> Path | None:
    workdir = store.load_config().workdir
    return Path(workdir) if workdir else None


def use_workdir(workdir: Path | None) -> None:
    """The engine code running in this process (run list, paths) resolves its data in ``workdir``."""
    os.environ["VIDEO_GEN_APP"] = "1"
    if workdir is not None:
        os.environ["VIDEO_GEN_DATA"] = str(workdir)


def require_workdir() -> Path:
    workdir = current_workdir()
    if workdir is None:
        raise HTTPException(409, "Choisissez d'abord le dossier de travail (Réglages).")
    return workdir


def output_dir() -> Path:
    return require_workdir() / "output"


def default_reveal(path: Path) -> None:
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)])


def _info(ctx: AppContext) -> AppInfo:
    workdir = current_workdir()
    return AppInfo(
        version=__version__,
        workdir=str(workdir) if workdir else None,
        default_workdir=str(store.default_workdir()),
        settings_file=str(store.settings_path()),
        can_pick_folder=ctx.pick_folder is not None,
    )


def _key_states() -> list[KeyState]:
    status = keystore.key_status()
    return [
        KeyState(name=spec.name, label=spec.label, purpose=spec.purpose, url=spec.url, set=status[spec.name])
        for spec in keystore.KEYS
    ]


def validation_messages(error: ValidationError) -> list[str]:
    """Pydantic errors as short French lines (``voice.speed : nombre attendu``)."""
    translations = {
        "float_parsing": "nombre attendu",
        "int_parsing": "nombre entier attendu",
        "bool_parsing": "oui/non attendu",
        "missing": "valeur obligatoire",
        "string_type": "texte attendu",
        "list_type": "liste attendue",
        "extra_forbidden": "réglage inconnu",
    }
    lines = []
    for err in error.errors():
        where = ".".join(str(part) for part in err["loc"]) or "réglages"
        lines.append(f"{where} : {translations.get(err['type'], err['msg'])}")
    return lines


# ----------------------------------------------------------------------------- app


def _start_with_no_scene_chosen(run_dir: Path) -> None:
    """Once the key frames are validated, the app starts the animation with no scene chosen.

    The engine's rule stays ``None`` = every scene (CLI, agents); only the app writes the explicit empty list,
    so that nothing is animated, and paid, before the user ticked the scenes. A choice already made is kept.
    """
    from ..engines.clips.generator import ClipGenerator

    clips = run_dir / CLIPS_DIR
    if ClipGenerator.selection(clips) is None:
        count = len(run_files.read_script(run_dir).get("scenes") or [])
        ClipGenerator.set_selection(clips, [], count)


def _start_without_clip_if_none(run_dir: Path) -> None:
    """Validating an image one by one also means « nothing chosen to animate yet » (#223).

    Without it the selection stays ``None`` (every scene) and a later assembly would plan paid clips nobody asked
    for. A run that already has clips keeps its selection: those clips were wanted.
    """
    clips = run_dir / CLIPS_DIR
    if clips.is_dir() and any(clips.glob("scene_*.mp4")):
        return
    _start_with_no_scene_chosen(run_dir)


def create_app(ctx: AppContext | None = None) -> FastAPI:
    ctx = ctx or AppContext()
    store.migrate_settings()
    keystore.begin_launch()
    app = FastAPI(title="Video Generator", version=__version__, docs_url=None, redoc_url=None)
    app.state.ctx = ctx
    updater = self_update.SelfUpdater(
        ctx.update_system or self_update.current_system(), lambda: ctx.jobs.running_count(), current_workdir
    )
    app.state.updater = updater
    use_workdir(current_workdir())

    @app.exception_handler(StarletteHTTPException)
    async def refusal(request: Request, error: StarletteHTTPException) -> Response:
        if isinstance(error.detail, str):
            error = StarletteHTTPException(error.status_code, for_screen(error.detail), error.headers)
        return await http_exception_handler(request, error)

    @app.exception_handler(keystore.KeychainUnavailableError)
    async def keychain_error(request: Request, error: keystore.KeychainUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in _LOCAL_HOSTS:
            return JSONResponse({"detail": "Hôte refusé"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            origin_host = origin.split("://", 1)[-1].rsplit(":", 1)[0]
            if origin_host not in _LOCAL_HOSTS:
                return JSONResponse({"detail": "Origine refusée"}, status_code=403)
        if request.url.path == "/api/health":
            return await call_next(request)
        given = request.query_params.get("token")
        if given is not None and request.method == "GET" and secrets.compare_digest(given, ctx.token):
            # Opening URL of the window: keep the token in a cookie and drop it from the address.
            redirect = RedirectResponse(request.url.remove_query_params("token").path or "/", status_code=303)
            redirect.set_cookie(TOKEN_COOKIE, ctx.token, httponly=True, samesite="strict")
            return redirect
        token = request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE) or ""
        if not secrets.compare_digest(token, ctx.token):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "Jeton manquant ou invalide"}, status_code=401)
            return HTMLResponse(
                "<h1>Accès refusé</h1><p>Ouvrez Video Generator depuis l'application.</p>", status_code=401
            )
        closing = updater.quitting and request.method not in ("GET", "HEAD", "OPTIONS")
        if closing and not request.url.path.startswith("/api/update"):
            return JSONResponse({"detail": "L'application se ferme pour se mettre à jour."}, status_code=409)
        return await call_next(request)

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(ok=True, version=__version__)

    # ------------------------------------------------------------- working folder

    @app.get("/api/app", response_model=AppInfo)
    def app_info() -> AppInfo:
        return _info(ctx)

    @app.put("/api/app/workdir", response_model=AppInfo)
    def set_workdir(body: WorkdirRequest) -> AppInfo:
        path = Path(body.path).expanduser()
        if not path.is_absolute():
            raise HTTPException(422, "Indiquez un chemin complet (par exemple ~/Documents/Video Generator).")
        try:
            path.mkdir(parents=True, exist_ok=True)
            (path / "output").mkdir(exist_ok=True)
        except OSError as e:
            raise HTTPException(422, f"Impossible de créer ce dossier : {e}") from e
        config = store.load_config()
        config.workdir = str(path.resolve())
        store.save_config(config)
        use_workdir(path.resolve())
        return _info(ctx)

    @app.post("/api/app/pick-folder", response_model=PickedFolder)
    def pick_any_folder(body: PickFolderRequest | None = None) -> PickedFolder:
        """The folder chosen in the system picker (for a setting of the form). 501 without a window."""
        if ctx.pick_folder is None:
            raise HTTPException(501, "Sélecteur de dossier indisponible : saisissez le chemin.")
        typed = (body.start if body else None) or ""
        folder = expand(typed)
        start = str(folder) if folder is not None and folder.is_absolute() and folder.is_dir() else None
        return PickedFolder(path=ctx.pick_folder(start))

    @app.post("/api/app/workdir/pick", response_model=PickedFolder)
    def pick_workdir() -> PickedFolder:
        if ctx.pick_folder is None:
            raise HTTPException(501, "Sélecteur de dossier indisponible : saisissez le chemin.")
        start = current_workdir() or store.default_workdir().parent
        return PickedFolder(path=ctx.pick_folder(str(start)))

    @app.post("/api/app/open")
    def reveal(body: OpenRequest) -> dict[str, bool]:
        folder = require_workdir()
        if body.run is not None:
            run = run_folder(folder / "output", body.run)
            if run is None:
                raise HTTPException(404, "Run introuvable")
            folder = run
        (ctx.reveal or default_reveal)(folder)
        return {"ok": True}

    # ------------------------------------------------------------- runs

    def _settings() -> Settings:
        try:
            return store.load_settings_for_app()
        except ValueError:
            return Settings()

    balance_book = balances_api.BalanceBook(_settings, current_workdir)
    balances_api.register(app, balance_book, _settings)

    @app.get("/api/runs", response_model=list[RunSummary])
    def runs() -> list[RunSummary]:
        return list_runs(output_dir())

    def _run(run: str) -> Path:
        folder = run_folder(output_dir(), run)
        if folder is None:
            raise HTTPException(404, "Run introuvable")
        return folder

    @app.get("/api/runs/{run}", response_model=RunDetail)
    def run_detail(run: str) -> RunDetail:
        return build_detail(_run(run), _settings(), _running_stage(run))

    @app.get("/api/runs/{run}/events", include_in_schema=False)
    async def run_events(run: str, request: Request) -> StreamingResponse:
        """Server-sent events: the front reloads the run when a task changes its files."""
        folder = _run(run)
        stop = asyncio.Event()

        async def stream() -> AsyncIterator[str]:
            try:
                async for message in watch_run(folder, stop):
                    if await request.is_disconnected():
                        break
                    yield message
            finally:
                stop.set()

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @app.get("/api/runs/{run}/files/{path:path}")
    def run_file(run: str, path: str, v: str | None = None) -> FileResponse:
        """A file of the run (images, audio, clips, final video). Range requests are honoured (seeking)."""
        folder = _run(run)
        target = (folder / path).resolve()
        if not target.is_relative_to(folder.resolve()) or not target.is_file():
            raise HTTPException(404, "Fichier introuvable")
        # A versioned URL changes with the file: it may be cached; an unversioned one never.
        cache = "private, max-age=31536000, immutable" if v else "no-store"
        return FileResponse(target, headers={"Cache-Control": cache})

    # ------------------------------------------------------------- tasks

    def _busy(run: str, run_dir: Path) -> None:
        from ..core.run_lock import is_locked

        if ctx.jobs.running_for(run) is not None or is_locked(run_dir):
            raise HTTPException(409, "Ce run est déjà en cours de traitement : attendez la fin de la tâche en cours.")

    def _start(args: list[str], label: str, run: str | None = None, run_dir: Path | None = None) -> JobView:
        try:
            return ctx.jobs.start(args, label, run, run_dir).view(events=False)
        except RunBusyError as e:
            raise HTTPException(409, str(e)) from e

    def _needs_confirmation(plan: Plan) -> JSONResponse:
        # Low-balance alert (#125): from the cache, or one short read; no balance known = no alert, never an error.
        settings = _settings()
        needed = set(balances_api.plan_services(plan, settings))
        plan.warnings = balances_api.low_balance_warnings(plan, settings, balance_book.for_plan(needed))
        return JSONResponse(
            {"detail": "Action payante : confirmez le coût estimé.", "plan": plan.model_dump(mode="json")},
            status_code=409,
        )

    @app.get("/api/plan/new", response_model=Plan)
    def plan_new() -> Plan:
        return plan_new_video(_settings())

    @app.post("/api/runs", response_model=JobView)
    def new_video(body: NewVideo) -> Response | JobView:
        topic = body.topic.strip()
        if not topic:
            raise HTTPException(422, "Indiquez un sujet")
        try:
            brief = check_brief(body.brief)
            angle, context = check_angle(body.angle, body.context)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        duration = _checked_duration(body.duration)
        require_workdir()
        plan = plan_new_video(_settings())
        if plan.paid and not body.confirmed:
            return _needs_confirmation(plan)
        # Only the script now: the other stages are validated one by one in the run page.
        args = ["generate", topic, "--until", "script"]
        if duration is not None and list(duration) != list(_settings().project.target_duration_seconds):
            args += ["--duration", f"{duration[0]}-{duration[1]}"]
        if brief:
            args += ["--brief", brief]
        extras = (("title", body.title.strip()), ("angle", angle), ("context", context), ("emotion", body.emotion))
        for name, value in extras:
            if value:
                args.append(f"--{name}={value}")
        return _start(args, f"Nouvelle vidéo : {body.title.strip() or topic}")

    @app.get("/api/themes", response_model=SuggestedThemes | None)
    def last_themes() -> SuggestedThemes | None:
        return load_themes(_settings().output_dir)

    @app.post("/api/suggest", response_model=JobView)
    def suggest(body: SuggestRequest) -> Response | JobView:
        require_workdir()
        count = max(1, min(20, body.count))
        if not body.confirmed:
            plan = Plan(action="suggest")
            plan.add("suggest", "Suggestions de thèmes (Claude)", costing.estimate_suggest(_settings(), count), count)
            return _needs_confirmation(plan)
        args = ["suggest", "--count", str(count), "--json"]
        if body.seed and body.seed.strip():
            args += ["--seed", body.seed.strip()]
        return _start(args, "Suggestions de thèmes")

    @app.get("/api/runs/{run}/plan", response_model=Plan)
    def run_plan(
        run: str,
        action: Literal["resume", "regenerate", "animate", "assemble"] = "resume",
        step: str | None = None,
        scenes: str | None = None,
        model: str | None = None,
        stage: str | None = None,
    ) -> Plan:
        if stage is not None:
            # The cost of one validation stage (« Valider et continuer »), not of the whole run.
            try:
                return plan_stage(_run(run), _settings(), stage, model)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
        chosen = [int(n) for n in scenes.split(",") if n.strip().isdigit()] if scenes else None
        try:
            return plan_run(_run(run), _settings(), action, step, chosen, model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/jobs", response_model=JobView)
    def run_job(run: str, body: RunAction) -> Response | JobView:
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        duration = _checked_duration(body.duration)
        try:
            plan = plan_run(run_dir, settings, body.action, body.step, body.scenes, body.model, duration)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(item.step == "clips" for item in plan.items):
            _check_clip_key(settings, body.model)
        if (plan.paid or body.accept_factcheck) and not body.confirmed:
            return _needs_confirmation(plan)
        return _start(action_args(body, run_dir), action_label(body), run, run_dir)

    @app.post("/api/runs/{run}/script/review", response_model=JobView)
    def review_script(run: str, body: ReviewRequest) -> Response | JobView:
        """Read the script as a viewer who knows nothing: ~0,02 $, nothing is rewritten, no stage is invalidated."""
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        if not settings.review.enabled:
            raise HTTPException(422, "La relecture est désactivée dans les réglages (Relecture du script).")
        try:
            run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        plan = Plan(action="review")
        plan.add("review", "Relecture du script (Claude)", costing.estimate_review(settings), count=1)
        if not body.confirmed:
            return _needs_confirmation(plan)
        return _start(["review", str(run_dir)], "Relire le script", run, run_dir)

    @app.post("/api/runs/{run}/script/rewrite", response_model=JobView)
    def rewrite_script(run: str, body: RewriteRequest) -> Response | JobView:
        """Propose a rewrite (#299, #360): the points of the reading, instructions, or both. Nothing is applied."""
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        instructions = body.instructions.strip()
        if len(instructions) > MAX_INSTRUCTIONS:
            raise HTTPException(422, f"La consigne fait plus de {MAX_INSTRUCTIONS} caractères : raccourcissez-la.")
        record = ReviewRecord.load(run_dir / REVIEW)
        try:
            current = record is not None and record.texts_hash == texts_hash(run_files.read_script(run_dir))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        points = body.include_points and current and record is not None and record.has_findings
        if not points and not instructions:
            raise HTTPException(422, "Rien à réécrire : écrivez une consigne, ou relisez le script.")
        plan = Plan(action="rewrite")
        plan.add("rewrite", "Réécriture du script (Claude)", costing.estimate_rewrite(settings), count=1)
        if not body.confirmed:
            return _needs_confirmation(plan)
        args = ["review", str(run_dir), "--rewrite", "--yes", f"--instructions={instructions}"]
        if not points:
            args.append("--no-points")
        return _start(args, "Réécrire le script", run, run_dir)

    @app.post("/api/runs/{run}/script/rewrite/accept", response_model=ScriptSaved)
    def accept_rewrite(run: str, body: RewriteAccept) -> ScriptSaved:
        """Apply a proposed scene and those linked to it, all at once or not at all (#360)."""
        run_dir = _editable(run)
        settings = rs_settings(run_dir, _settings())
        proposal = Rewrite.load(run_dir / REWRITE)
        group = proposal.group_of(body.scene) if proposal else []
        if proposal is None or not group:
            raise HTTPException(422, "Aucune proposition pour cette scène.")
        try:
            before = run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if proposal.outdated(before, group):
            raise HTTPException(
                409, "Le script a changé depuis cette proposition : redemandez la réécriture. Rien n'est enregistré."
            )
        return _save_edited(run_dir, settings, before, apply_rewrite(before, group), body.silent_voice)

    def _save_edited(
        run_dir: Path,
        settings: Settings,
        before: dict[str, Any],
        raw: dict[str, Any],
        silent: bool = False,
        plans_only: bool = False,
    ) -> ScriptSaved:
        """The one way an edited script is written."""
        check = editing.check_script(raw, settings)
        if not check.valid:
            raise HTTPException(422, check.error or "Script invalide")
        # The fingerprint of « Script » is the whole file: a change made from « Ambiance » or « Publication » must not
        # send it back to « to redo » (#407). Read before writing: a script already stale stays so.
        # ``plans_only``: images accepted from « Ambiance » or « Scènes » (#434), no spoken text changes.
        keeps_script = (plans_only or editing.outside_script(before, raw)) and any(
            view.stage == "script" and view.status == "validated" for view in stage_states(run_dir, settings)
        )
        editing.keep_original(run_dir)
        editing.save_script(run_dir, raw)
        if keeps_script:
            revalidate_after_edit(run_dir, settings, "script")
        if silent_voice.keep_voice(run_dir, settings, before, raw, silent) and silent:
            revalidate_after_edit(run_dir, settings, "script")  # the person has just written this very text
        return ScriptSaved(
            check=check,
            plan=plan_run(run_dir, settings, "resume"),
            clip_plan=plan_run(run_dir, settings, "animate"),
        )

    @app.post("/api/runs/{run}/script/proofread", response_model=JobView)
    def proofread_script(run: str, body: ReviewRequest) -> Response | JobView:
        """Spelling and grammar proposals (#303): nothing is changed and no stage is invalidated."""
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        try:
            run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        plan = Plan(action="proofread")
        plan.add("proofread", "Relecture orthographique (Claude)", costing.estimate_proofreading(settings), count=1)
        if not body.confirmed:
            return _needs_confirmation(plan)
        return _start(["proofread", str(run_dir)], "Relire l'orthographe", run, run_dir)

    @app.post("/api/runs/{run}/scenes/{index}/motion", response_model=JobView)
    def rewrite_motion(run: str, index: int, body: MotionRequest) -> Response | JobView:
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        if not 0 <= index < len(run_files.read_script(run_dir).get("scenes") or []):
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        plan = Plan(action="motion")
        plan.add("motion", f"Mouvement de la scène {index + 1} (Claude)", costing.estimate_motion(settings, 1), count=1)
        if not body.confirmed:
            return _needs_confirmation(plan)
        args = ["regenerate", str(run_dir), "motion", "--scene", str(index), "--propose"]
        hint = " ".join((body.hint or "").split())
        if hint:
            args.append(f"--hint={hint}")
        return _start(args, f"Réécrire le mouvement (scène {index + 1})", run, run_dir)

    def _running_stage(run: str) -> str | None:
        """The validation stage a task of this run is making, from its command line."""
        job = ctx.jobs.running_for(run)
        if job is None or not job.command:
            return None
        command = job.command
        if command[0] in ("resume", "generate") and "--until" in command:
            return command[command.index("--until") + 1]
        return {"animate": "clips", "assemble": "assemble"}.get(command[0])

    def _stage_args(stage: str, run_dir: Path, model: str | None) -> list[str]:
        args = job_args(stage, run_dir)
        if args is None:
            raise HTTPException(422, f"« {LABELS[stage]} » ne se lance pas ici.")
        if stage == "clips" and model:
            args += ["--model", model]
        return args

    @app.post("/api/runs/{run}/stages/{stage}/validate", response_model=StageResult)
    def validate_stage_route(run: str, stage: str, body: StageValidate) -> Response | StageResult:
        """Validate ``stage``; with ``continue``, start the next stage (after its confirmation, if paid).

        A paid next stage is refused with its plan (409) before anything is validated, so a refusal never
        leaves a half-done step.
        """
        run_dir = _run(run)
        if stage not in VALIDATABLE:
            raise HTTPException(422, f"Étape inconnue ou sans validation : {stage}")
        _busy(run, run_dir)
        settings = _settings()
        following = next_stage(stage) if body.continue_ else None
        while following is not None and any(
            v.stage == following and v.status == "skipped" for v in stage_states(run_dir, settings)
        ):
            following = next_stage(following)  # a stage that does not apply (e.g. « Accroche » off) is passed
        if following in MANUAL_START:
            following = None  # never started from here: the stage needs choices before it can be paid
        if following is not None and job_args(following, run_dir) is not None:
            if following == "clips":
                _check_clip_key(settings, body.model)
            try:
                plan = plan_stage(run_dir, settings, following, body.model)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            if plan.paid and not body.confirmed:
                return _needs_confirmation(plan)
        try:
            with run_lock(run_dir, "validate"):
                states = validate_stage(run_dir, settings, stage, body.accept_factcheck)
                if stage == "keyframes":
                    _start_with_no_scene_chosen(run_dir)
                    states = stage_states(run_dir, settings)
        except (ValueError, RunLockedError) as e:
            raise HTTPException(409, str(e)) from e
        job = None
        if following is not None and job_args(following, run_dir) is not None:
            job = _start(
                _stage_args(following, run_dir, body.model),
                f"Lancer : {screen_label(following)}",
                run,
                run_dir,
            )
        return StageResult(stages=states, job=job)

    @app.post("/api/runs/{run}/scenes/{index}/validate", response_model=SceneValidated)
    def validate_scene_route(run: str, index: int) -> SceneValidated:
        """Validate every part of one scene at once (free, all or nothing, one run lock)."""
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        before = scene_states(run_dir, settings)
        if not 0 <= index < len(before):
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {len(before)}).")
        try:
            with run_lock(run_dir, "validate"):
                # Same rule as validating an image alone (#223), but only once the image exists: a refused
                # request writes nothing.
                if before[index]["image"].status in ("to_validate", "stale", "validated"):
                    _start_without_clip_if_none(run_dir)
                states, next_scene = validate_scene(run_dir, settings, index)
                stages = stage_states(run_dir, settings)
        except (ValueError, RunLockedError) as e:
            raise HTTPException(409, str(e)) from e
        return SceneValidated(scenes=states, stages=stages, next_scene=next_scene)

    @app.post("/api/runs/{run}/scenes/{index}/{part}/validate", response_model=SceneStatesResult)
    def validate_scene_part_route(run: str, index: int, part: str) -> SceneStatesResult:
        """Validate the image, the animation or the montage of one scene (free)."""
        return _scene_part(run, index, part, validate_part)

    @app.post("/api/runs/{run}/scenes/{index}/{part}/reopen", response_model=SceneStatesResult)
    def reopen_scene_part_route(run: str, index: int, part: str) -> SceneStatesResult:
        """Forget the validation of one part of a scene (free): no file and no other part changes."""
        return _scene_part(run, index, part, reopen_part)

    def _scene_part(run: str, index: int, part: str, action: Any) -> SceneStatesResult:
        run_dir = _run(run)
        if part not in PARTS:
            raise HTTPException(422, f"Partie inconnue : {part} (image, animation ou montage).")
        _busy(run, run_dir)
        settings = _settings()
        count = len(scene_states(run_dir, settings))
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        try:
            with run_lock(run_dir, "validate"):
                if part == "image" and action is validate_part:
                    _start_without_clip_if_none(run_dir)
                action(run_dir, settings, index, part)
                states = scene_states(run_dir, settings)
                stages = stage_states(run_dir, settings)
        except (ValueError, RunLockedError) as e:
            raise HTTPException(409, str(e)) from e
        return SceneStatesResult(scenes=states, stages=stages)

    @app.post("/api/runs/{run}/stages/{stage}/run", response_model=JobView)
    def run_stage(run: str, stage: str, body: StageRun) -> Response | JobView:
        """Make (or make again) ``stage``, once every earlier stage is validated. Paid ones need ``confirmed``."""
        run_dir = _run(run)
        if stage not in VALIDATABLE:
            raise HTTPException(422, f"Étape inconnue ou sans lancement : {stage}")
        _busy(run, run_dir)
        settings = _settings()
        states = {view.stage: view for view in stage_states(run_dir, settings)}
        for earlier in VALIDATABLE[: VALIDATABLE.index(stage)]:
            if states[earlier].status not in ("validated", "skipped"):
                raise HTTPException(409, f"Validez d'abord « {LABELS[earlier]} ».")
        if stage == "clips":
            from ..engines.clips.generator import ClipGenerator

            if ClipGenerator.selection(run_dir / CLIPS_DIR) == []:
                raise HTTPException(
                    422, "Aucune scène à animer : cochez au moins une scène, ou validez l'étape sans animation."
                )
            _check_clip_key(settings, body.model)
        try:
            plan = plan_stage(run_dir, settings, stage, body.model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if plan.paid and not body.confirmed:
            return _needs_confirmation(plan)
        return _start(_stage_args(stage, run_dir, body.model), f"Lancer : {screen_label(stage)}", run, run_dir)

    @app.get("/api/jobs", response_model=list[JobView])
    def jobs(run: str | None = None) -> list[JobView]:
        return [job.view(events=False) for job in ctx.jobs.all() if run is None or job.run == run]

    @app.get("/api/jobs/{job_id}", response_model=JobView)
    def job(job_id: str) -> JobView:
        found = ctx.jobs.get(job_id)
        if found is None:
            raise HTTPException(404, "Tâche introuvable")
        return found.view()

    @app.post("/api/jobs/{job_id}/stop", response_model=JobView)
    def stop_job(job_id: str) -> JobView:
        if ctx.jobs.get(job_id) is None:
            raise HTTPException(404, "Tâche introuvable")
        return ctx.jobs.stop(job_id).view(events=False)

    @app.get("/api/jobs/{job_id}/events", include_in_schema=False)
    async def job_events(job_id: str, request: Request, start: int = 0) -> StreamingResponse:
        """Server-sent events of a task: past events first, then the new ones, until it ends."""
        found = ctx.jobs.get(job_id)
        if found is None:
            raise HTTPException(404, "Tâche introuvable")

        async def stream() -> AsyncIterator[str]:
            sent = start
            while True:
                events = list(found.events)
                for event in events[sent:]:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                sent = max(sent, len(events))
                if found.status != "running" and sent >= len(found.events):
                    yield f"event: end\ndata: {found.status}\n\n"
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------- corrections

    def _secrets() -> list[str]:
        return [os.environ.get(name, "") for name in keystore.KEY_NAMES] + keystore.secret_values()

    def _keys_set() -> dict[str, bool]:
        try:
            return keystore.key_status()
        except keystore.KeychainUnavailableError:
            return {}

    def _record_task(job: Job, status: str) -> None:
        folder = run_folder(output_dir(), job.run) if job.run else None
        if folder is None:
            return
        secrets = _secrets()
        record = task_record(job, status, lambda text: redact(text, secrets, current_workdir()))
        task_log.append(folder, record)

    ctx.jobs.on_end = _record_task

    def _bug_report(run_dir: Path | None, body: BugReportRequest) -> BugReportView:
        secrets = _secrets()
        tasks = None
        if run_dir is None:
            tasks = [task_record(j, j.status, lambda t: redact(t, secrets, current_workdir())) for j in ctx.jobs.all()]
        built = build_report(
            _settings(),
            run_dir,
            scene=body.scene,
            note=body.note,
            keys_set=_keys_set(),
            secrets=secrets,
            workdir=current_workdir(),
            tasks=tasks[::-1] if tasks else None,
            mode="app",
            update_log=updater.log_tail() if run_dir is None else None,
        )
        return BugReportView(title=built.title, text=built.text, omitted=built.omitted, size=built.size)

    @app.post("/api/bug-report", response_model=BugReportView)
    def app_bug_report(body: BugReportRequest) -> BugReportView:
        """The report of the app alone (read only, free)."""
        return _bug_report(None, body)

    @app.post("/api/runs/{run}/bug-report", response_model=BugReportView)
    def run_bug_report(run: str, body: BugReportRequest) -> BugReportView:
        """The report of one video (read only, free, even while a task works on it)."""
        return _bug_report(_run(run), body)

    def _editable(run: str) -> Path:
        run_dir = _run(run)
        _busy(run, run_dir)
        return run_dir

    engine2d_api.register(app, _run, _editable, _settings, _start, _needs_confirmation)
    hook_api.register(app, _run, _editable, _settings, _start, _needs_confirmation)
    titles_api.register(app, _run, _editable, _settings, _start, _needs_confirmation, _save_edited)
    shots_api.register(app, _run, _editable, _settings, _start, _needs_confirmation, _save_edited)
    archive_api.register(app, _run, _editable, _settings, _start, _needs_confirmation)
    ambience_api.register(
        app, _run, _editable, _settings, _start, _needs_confirmation, lambda: keystore.get_key("ELEVENLABS_API_KEY")
    )

    @app.post("/api/runs/{run}/script/redraw-plan", response_model=Plan)
    def redraw_plan_route(run: str, patch: editing.ScriptPatch) -> Plan:
        """What a change not saved yet would have drawn again (the « Ambiance » stage, #407). Free."""
        run_dir = _run(run)
        try:
            raw = editing.apply_patch(run_files.read_script(run_dir), patch)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return plan_redraw(run_dir, rs_settings(run_dir, _settings()), raw)

    @app.post("/api/runs/{run}/script/check", response_model=editing.ScriptCheck)
    def check_script(run: str, patch: editing.ScriptPatch) -> editing.ScriptCheck:
        run_dir = _run(run)
        try:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, patch)
        except ValueError as e:
            return editing.ScriptCheck(valid=False, error=str(e))
        settings = rs_settings(run_dir, _settings())
        check = editing.check_script(raw, settings)
        if check.valid:
            check.voice = silent_voice.voice_impact(run_dir, settings, before, raw)
        return check

    def _drawing(run_dir: Path, index: int) -> tuple[Settings, Script, image_texts.Drawing]:
        settings = rs_settings(run_dir, _settings())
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
        run_dir = _run(run)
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
        run_dir = _run(run)
        _busy(run, run_dir)
        settings, _script, plan = _drawing(run_dir, index)
        number = index + 1
        args = ["regenerate", str(run_dir), "image-text", "--scene", str(index)]
        instructions = " ".join(body.instructions.split()) if body.instructions is not None else None
        if body.action == "rewrite":
            if not instructions:
                raise HTTPException(422, "Écrivez une consigne de réécriture.")
            if len(instructions) > MAX_IMAGE_INSTRUCTIONS:
                raise HTTPException(422, f"La consigne fait plus de {MAX_IMAGE_INSTRUCTIONS} caractères.")
            label, estimate = "Réécrire la description", costing.estimate_image_rewrite(settings)
            args.append(f"--hint={instructions}")
        else:
            estimate = costing.estimate_image_translation(settings)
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
            return _needs_confirmation(charge)
        return _start(args, f"{label} (scène {number})", run, run_dir)

    @app.post("/api/runs/{run}/scenes/{index}/image-text/accept", response_model=ScriptSaved)
    def accept_image_text(run: str, index: int) -> ScriptSaved:
        """Write the proposed texts in the script. Free: nothing is drawn again."""
        run_dir = _editable(run)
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
        saved = _save_edited(run_dir, settings, before, raw)
        image_texts.keep_french(run_dir, {new.after: new.after_fr for new in proposal.fields})
        image_texts.save_proposal(run_dir, index, None)
        return saved

    @app.delete("/api/runs/{run}/scenes/{index}/image-text", status_code=204)
    def reject_image_text(run: str, index: int) -> None:
        image_texts.save_proposal(_editable(run), index, None)

    @app.put("/api/runs/{run}/script", response_model=ScriptSaved)
    def save_script(run: str, patch: editing.ScriptPatch) -> ScriptSaved:
        run_dir = _editable(run)
        settings = rs_settings(run_dir, _settings())
        try:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, patch)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return _save_edited(run_dir, settings, before, raw, bool(patch.silent_voice))

    @app.put("/api/runs/{run}/scenes/{index}/factcheck-fix", response_model=FactcheckFixed)
    def fix_contested_scene(run: str, index: int, body: FactcheckFix) -> FactcheckFixed:
        """Correct the text and claims of a scene the fact-check contested, without leaving the stage.

        Same save path as ``PUT /script``; the stage « Script » stays validated when it was, the stage
        « Vérification » becomes stale (to be checked again, with a confirmation).
        """
        from ..core.run_state import FACTCHECK
        from ..engines.factcheck.fact_checker import FactCheckReport

        run_dir = _editable(run)
        settings = rs_settings(run_dir, _settings())
        try:
            report = FactCheckReport.load(run_dir / FACTCHECK)
        except (OSError, ValueError) as e:
            raise HTTPException(422, "Pas de vérification des faits à corriger pour cette vidéo.") from e
        if not any(c.scene == index and c.verdict != "confirmed" for c in report.checks):
            raise HTTPException(422, f"La scène {index + 1} n'a aucune affirmation fausse, douteuse ou non vérifiée.")
        raw_before = run_files.read_script(run_dir)
        before = (raw_before.get("scenes") or [{}] * (index + 1))[index] if index >= 0 else {}
        try:
            raw = editing.apply_patch(
                raw_before,
                editing.ScriptPatch(scenes=[editing.ScenePatch(index=index, text=body.text, claims=body.claims)]),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        check = editing.check_script(raw, settings)
        if not check.valid:
            raise HTTPException(422, check.error or "Script invalide")
        warnings = []
        if before.get("text", "").strip() != body.text.strip() and before.get("claims") == raw["scenes"][index].get(
            "claims"
        ):
            warnings.append(
                "Le texte a changé mais pas les affirmations : la vérification portera sur les anciennes affirmations."
            )
        try:
            with run_lock(run_dir, "factcheck-fix"):
                editing.keep_original(run_dir)
                editing.save_script(run_dir, raw)
                silent_voice.keep_voice(run_dir, settings, raw_before, raw, bool(body.silent_voice))
                states = revalidate_after_edit(run_dir, settings, "script")
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return FactcheckFixed(
            check=check, stages=states, plan=plan_stage(run_dir, settings, "factcheck"), warnings=warnings
        )

    def _restructure(
        run: str, change: Callable[[dict[str, Any]], tuple[dict[str, Any], dict[int, int], list[str]]]
    ) -> Restructured:
        """Adds, removes or moves a scene (#300): the script, then the verdicts that follow their scene."""
        run_dir = _editable(run)
        settings = rs_settings(run_dir, _settings())
        try:
            with run_lock(run_dir, "scenes"):
                allowed, reason = scene_structure.scene_edit_allowed(run_dir)
                if not allowed:
                    raise HTTPException(409, reason)
                before = run_files.read_script(run_dir)
                raw, mapping, warnings = change(before)
                editing.keep_original(run_dir)
                editing.save_script(run_dir, raw)
                scene_structure.move_factcheck(run_dir, mapping)
                if editing.check_script(raw, settings).valid:
                    revalidate_after_edit(run_dir, settings, "script")
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return Restructured(warnings=warnings, stages=stage_states(run_dir, settings))

    @app.post("/api/runs/{run}/script/scenes", response_model=Restructured)
    def add_scene(run: str, body: NewScene) -> Restructured:
        return _restructure(run, lambda raw: (*scene_structure.insert_scene(raw, body.index, body.beat), []))

    @app.delete("/api/runs/{run}/script/scenes/{index}", response_model=Restructured)
    def remove_scene(run: str, index: int, confirmed: bool = False) -> Restructured:
        if not confirmed:
            raise HTTPException(422, "La suppression d'une scène doit être confirmée.")
        minimum = rs_settings(_run(run), _settings()).project.scene_count[0]
        return _restructure(run, lambda raw: scene_structure.delete_scene(raw, index, minimum))

    @app.post("/api/runs/{run}/script/scenes/{index}/move", response_model=Restructured)
    def move_scene(run: str, index: int, body: MoveScene) -> Restructured:
        return _restructure(run, lambda raw: (*scene_structure.move_scene(raw, index, body.direction), []))

    @app.post("/api/runs/{run}/script/scenes/{index}/plan", response_model=JobView)
    def propose_scene_plan(run: str, index: int, body: ReviewRequest) -> Response | JobView:
        """Claude proposes the shot of one scene: paid, nothing is applied."""
        run_dir = _run(run)
        _busy(run, run_dir)
        settings = _settings()
        try:
            scenes = run_files.read_script(run_dir).get("scenes") or []
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < len(scenes):
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        if not str(scenes[index].get("text", "")).strip():
            raise HTTPException(422, f"Écrivez d'abord le texte de la scène {index + 1}, puis enregistrez.")
        plan = Plan(action="plan")
        plan.add("plan", f"Plan de la scène {index + 1} (Claude)", costing.estimate_plan(settings), count=1)
        if not body.confirmed:
            return _needs_confirmation(plan)
        args = ["regenerate", str(run_dir), "plan", "--scene", str(index)]
        return _start(args, f"Écrire le plan de la scène {index + 1}", run, run_dir)

    @app.put("/api/runs/{run}/script/scenes/{index}/plan", response_model=Restructured)
    def save_scene_plan(run: str, index: int, body: ScenePlanBody) -> Restructured:
        """Keeps the shot of one scene, proposed or written by hand, while scenes may still change."""

        def change(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[int, int], list[str]]:
            scenes = raw.get("scenes") or []
            if not 0 <= index < len(scenes):
                raise ValueError(f"Scène {index + 1} inconnue")
            if not body.shot.frame.strip():
                raise ValueError("Décrivez l'image de départ.")
            scenes[index]["shot"] = body.shot.model_dump(mode="json", exclude_none=True)
            if body.staging is not None:
                scenes[index]["staging"] = body.staging.model_dump(mode="json", exclude_none=True)
            return raw, {i: i for i in range(len(scenes))}, []

        return _restructure(run, change)

    @app.get("/api/runs/{run}/script/original")
    def original_script(run: str) -> dict[str, Any]:
        original = editing.read_original(_run(run))
        if original is None:
            raise HTTPException(404, "Pas de version d'origine : le script n'a pas encore été modifié")
        return original

    @app.get("/api/runs/{run}/images/history", response_model=image_history.Usage)
    def images_history(run: str) -> image_history.Usage:
        """How many old image versions the run keeps and how much room they take (#256). Free; sizes come from here."""
        return image_history.usage(_run(run) / VISUALS_DIR)

    def _clear_history(run: str, places: list[str] | None, confirmed: bool) -> JSONResponse | HistoryCleared:
        run_dir = _editable(run)
        visuals = run_dir / VISUALS_DIR
        found = image_history.usage(visuals, places)
        if not confirmed:
            return JSONResponse(
                status_code=409,
                content={
                    "detail": f"{found.versions} anciennes images, {_megabytes(found.bytes)} Mo, seront supprimées "
                    "définitivement. Les images actuelles ne changent pas.",
                    "usage": found.model_dump(),
                },
            )
        try:
            done = image_history.clear(visuals, places)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return HistoryCleared(cleared=done, usage=image_history.usage(visuals))

    @app.delete("/api/runs/{run}/images/history", response_model=HistoryCleared)
    def clear_images_history(run: str, confirmed: bool = False) -> JSONResponse | HistoryCleared:
        """Delete every old image version of the run for good (#256); 409 with count and size until ``confirmed``."""
        return _clear_history(run, None, confirmed)

    @app.delete("/api/runs/{run}/images/{kind}/{name}/history", response_model=HistoryCleared)
    def clear_image_history(run: str, kind: str, name: str, confirmed: bool = False) -> JSONResponse | HistoryCleared:
        """Same for one image (a scene or a character): the other images keep their versions."""
        run_dir = _run(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), kind, name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return _clear_history(run, [image_history.place_of(run_dir / VISUALS_DIR, stem)], confirmed)

    @app.put("/api/runs/{run}/images/{kind}/{name}", response_model=Plan)
    async def drop_image(run: str, kind: str, name: str, request: Request) -> Plan:
        run_dir = _editable(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), kind, name)
            editing.drop_image(stem, await request.body(), run_dir / VISUALS_DIR)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return plan_run(run_dir, _settings(), "resume")

    @app.post("/api/runs/{run}/images/{kind}/{name}/restore", response_model=ImageRestored)
    def restore_image(run: str, kind: str, name: str, body: RestoreImage) -> ImageRestored:
        """Put an older version of an image back (#238). Free, under the run lock; the current image joins the history.

        The image becomes a choice of the person (like one dropped by hand): the next ``resume`` keeps it, even if
        it was made with another prompt. For a character, the shots showing it will be redrawn at the next
        ``resume`` (their reference changed): they are named in ``redrawn_scenes``, nothing is paid here.
        """
        from ..engines.images.visuals import KeyframeGenerator

        run_dir = _editable(run)
        raw = run_files.read_script(run_dir)
        try:
            stem = editing.image_stem(run_dir, raw, kind, name)
            visuals = run_dir / VISUALS_DIR
            with run_lock(run_dir, "restore-image"):
                index = KeyframeGenerator.load_index(visuals)
                entries = index.cast if kind == "cast" else index.scenes
                key = name if kind == "cast" else str(int(name))
                entries[key] = image_history.restore(visuals, stem, body.version, entries.get(key))
                KeyframeGenerator.save_index(visuals, index)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        shots = [
            i
            for i, scene in enumerate(raw.get("scenes") or [])
            if kind == "cast" and name in ((scene.get("shot") or {}).get("characters") or [])
        ]
        return ImageRestored(plan=plan_run(run_dir, _settings(), "resume"), redrawn_scenes=shots)

    @app.put("/api/runs/{run}/clips/selection", response_model=Plan)
    def set_clip_selection(run: str, body: ClipSelection) -> Plan:
        """Store which scenes ``animate`` will pay for. Nothing is paid here: the plan is returned for the cost."""
        from ..engines.clips.generator import ClipGenerator

        run_dir = _editable(run)
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
            ClipGenerator.set_selection(run_dir / CLIPS_DIR, body.scenes, count)
            return plan_run(run_dir, _settings(), "animate")
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/scenes/{index}/preview", response_model=JobView)
    def preview_scene(run: str, index: int) -> JobView:
        """Render one scene alone (image or clip, camera, effects and voice; no music). Free.

        A task of the worker, under ``run.lock``: when the run is busy, 409 at once, nothing waits.
        """
        run_dir = _editable(run)
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        _busy(run, run_dir)
        return _start(["preview", str(run_dir), str(index)], f"Aperçu de la scène {index + 1}", run, run_dir)

    @app.put("/api/runs/{run}/clips/scenes/{index}", response_model=SceneClipSettings)
    def set_scene_clip(run: str, index: int, body: SceneClipChoice) -> SceneClipSettings:
        """Choose the animation model and/or the duration of one scene. Free: nothing is paid before « Animer ».

        The model is never written to ``clips.model`` (only « Utiliser ce modèle par défaut » does that). A clip that
        already exists is kept; « Refaire cette animation » applies the new choice.
        """
        from ..core.clip_models import get_model
        from ..engines.clips.generator import ClipGenerator, clip_length

        run_dir = _editable(run)
        settings = _settings()
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
        clips_dir = run_dir / CLIPS_DIR
        try:
            with run_lock(run_dir, "clips-scene"):
                clips_dir.mkdir(exist_ok=True)
                stored = ClipGenerator.load_index(clips_dir)
                name = str(index)
                if "model" in body.model_fields_set:
                    if body.model is None:
                        stored.scene_models.pop(name, None)
                    else:
                        get_model(settings, body.model)  # unknown id: French message with the choices
                        _check_clip_key(settings, body.model)
                        stored.scene_models[name] = body.model
                if "duration" in body.model_fields_set:
                    if body.duration is None:
                        stored.scene_durations.pop(name, None)
                    else:
                        stored.scene_durations[name] = body.duration
                model = get_model(settings, stored.scene_models.get(name))
                chosen = stored.scene_durations.get(name)
                if chosen is not None and not model.min_duration <= chosen <= model.max_duration:
                    raise HTTPException(
                        422,
                        f"Durée de {chosen} s impossible avec {model.label} : "
                        f"{model.min_duration} à {model.max_duration} s.",
                    )
                ClipGenerator.save_index(clips_dir, stored)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        warnings: list[str] = []
        seconds: float | None = None
        with contextlib.suppress(OSError, ValueError, IndexError):
            seconds = Timeline.load(run_dir / TIMELINE).scenes[index].duration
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
            model=stored.scene_models.get(name),
            duration=chosen,
            default_duration=default,
            warnings=warnings,
            plan=plan_run(run_dir, settings, "animate"),
        )

    def _assembly_warnings(run_dir: Path, options: AssemblyOptions) -> list[str]:
        """What the edit would change of the flash choice, from the real timings (none before the voice exists)."""
        try:
            timeline = Timeline.load(run_dir / TIMELINE)
        except (OSError, ValueError):
            return []
        warnings = limit_flashes(options.flash_scenes, scene_starts([scene.duration for scene in timeline.scenes]))[1]
        warnings += limit_transitions(options.transition_scenes or [], len(timeline.scenes))[1]
        animated = _animated_scenes(run_dir)
        for index, move in sorted((options.camera_moves or {}).items()):
            if index in animated and move != "none":
                warnings.append(
                    f"scène {index + 1} : animée par un clip, le mouvement de caméra choisi n'aura aucun effet visible"
                )
        from ..engines.montage.scene_render import undrawn_2d_warning

        undrawn = undrawn_2d_warning(run_dir, len(timeline.scenes), animated)
        if undrawn:
            warnings.append(undrawn)
        return warnings

    def _animated_scenes(run_dir: Path) -> set[int]:
        """Scenes the video shows as a clip (selected for animation and with a clip on disk): no Ken Burns."""
        from ..core.clip_index import clip_file
        from ..engines.clips.generator import ClipGenerator

        if not _settings().clips.enabled:
            return set()
        clips_dir = run_dir / "clips"
        if not clips_dir.is_dir():
            return set()
        try:
            index = ClipGenerator.load_index(clips_dir)
        except ValueError:
            return set()
        return {
            i
            for i in range(len(run_files.read_script(run_dir).get("scenes") or []))
            if (index.selected is None or i in index.selected) and clip_file(clips_dir, i) is not None
        }

    def _kept(body: AssemblyChoice, previous: AssemblyOptions, name: str) -> Any:
        """The value of ``name`` in the request when it mentions it, else the one already stored."""
        return getattr(body, name) if name in body.model_fields_set else getattr(previous, name)

    def _camera_effective(run_dir: Path, options: AssemblyOptions, count: int) -> list[str]:
        cfg = _settings().assembler
        animated = _animated_scenes(run_dir) if count else set()
        moves = cfg.ken_burns_moves or ["in"]
        result = []
        for i in range(count):
            if i in animated or not cfg.ken_burns:
                result.append("none")
            else:
                result.append((options.camera_moves or {}).get(i) or moves[i % len(moves)])
        return result

    def _assembly_view(run_dir: Path) -> AssemblyView:
        options = AssemblyOptions.load(run_dir)
        try:
            scenes = run_files.read_script(run_dir).get("scenes") or []
        except ValueError:
            scenes = []
        turn = next((i for i, s in enumerate(scenes) if isinstance(s, dict) and s.get("beat") == "turn"), None)
        return AssemblyView(
            warnings=_assembly_warnings(run_dir, options),
            flash_scenes=options.flash_scenes,
            transition_scenes=options.transition_scenes or [],
            transition_suggestions=suggestions([s.get("beat") if isinstance(s, dict) else None for s in scenes]),
            music=options.music,
            music_default=resolve_music(_settings(), None).id,
            turn_scene=turn,
            scenes=len(scenes),
            camera_moves=options.camera_moves or None,
            camera_effective=_camera_effective(run_dir, options, len(scenes)),
            depth_choices=options.depth_choices or None,
            depth_default=_settings().assembler.motion2d_depth,
            depth_available=models_available(),
        )

    @app.get("/api/runs/{run}/assembly", response_model=AssemblyView)
    def get_assembly(run: str) -> AssemblyView:
        return _assembly_view(_run(run))

    @app.put("/api/runs/{run}/assembly", response_model=AssemblyView)
    def set_assembly(run: str, body: AssemblyChoice) -> AssemblyView:
        """Store the choices of the edit (flash scenes, music, camera). Free: nothing is made, the next « Assembler »
        applies them, and the stage Montage becomes « to redo »."""
        run_dir = _editable(run)
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        unknown = sorted({n for n in body.flash_scenes if not 0 <= n < count})
        if unknown:
            raise HTTPException(
                422, f"Scène(s) inconnue(s) pour le flash : {', '.join(map(str, unknown))} (la vidéo en a {count})."
            )
        wrong = sorted({n for n in body.transition_scenes or [] if not 0 < n < count})
        if wrong:
            raise HTTPException(
                422,
                f"Pas de transition possible en scène {', '.join(str(n + 1) for n in wrong)} : "
                f"choisissez une scène de 2 à {count}.",
            )
        if body.camera_moves:
            from ..core.assembly_options import CAMERA_MOVES

            bad_scene = sorted({n for n in body.camera_moves if not 0 <= n < count})
            if bad_scene:
                raise HTTPException(
                    422,
                    f"Scène(s) inconnue(s) pour la caméra : {', '.join(str(n + 1) for n in bad_scene)} "
                    f"(la vidéo en a {count}).",
                )
            bad_move = sorted({m for m in body.camera_moves.values() if m not in CAMERA_MOVES})
            if bad_move:
                raise HTTPException(
                    422,
                    f"Mouvement de caméra inconnu : {', '.join(bad_move)} (choix : {', '.join(CAMERA_MOVES)}).",
                )
        if body.depth_choices:
            if wrong_scene := sorted({n for n in body.depth_choices if not 0 <= n < count}):
                raise HTTPException(
                    422,
                    f"Scène(s) inconnue(s) pour la profondeur : {', '.join(str(n + 1) for n in wrong_scene)} "
                    f"(la vidéo en a {count}).",
                )
            if wrong_value := sorted({v for v in body.depth_choices.values() if v not in ("soft", "strong", "flat")}):
                raise HTTPException(
                    422, f"Profondeur inconnue : {', '.join(wrong_value)} (choix : soft, strong, flat)."
                )
        try:
            with run_lock(run_dir, "assembly"):
                # Read under the lock: a field the request does not mention keeps its value.
                music = body.music if "music" in body.model_fields_set else AssemblyOptions.load(run_dir).music
                previous = AssemblyOptions.load(run_dir)
                options = AssemblyOptions(
                    flash_scenes=sorted(set(body.flash_scenes)),
                    music=music,
                    camera_moves=_kept(body, previous, "camera_moves") or None,
                    transition_scenes=sorted(set(_kept(body, previous, "transition_scenes") or [])) or None,
                    depth_choices=_kept(body, previous, "depth_choices") or None,
                )
                options.save(run_dir)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return _assembly_view(run_dir)

    @app.get("/api/music", response_model=list[MusicView])
    def list_music() -> list[MusicView]:
        """The shipped CC0 tracks (grouped by mood in the front) and, when the file exists, « Ma musique »."""
        views = [
            MusicView(
                id=t.id,
                title=t.title,
                artist=t.artist,
                mood=t.mood,
                duration=t.duration,
                license=t.license,
                listen_url=f"/api/music/{t.id}/audio",
            )
            for t in load_catalog()
        ]
        mine = user_music(_settings())
        if mine is not None:
            views.append(
                MusicView(
                    id=MINE,
                    title="Ma musique",
                    mood=MINE_MOOD,
                    duration=round(probe_duration(mine), 1),
                    listen_url=f"/api/music/{MINE}/audio",
                )
            )
        for own in list_user_music(_settings())[0]:
            views.append(
                MusicView(
                    id=own.id,
                    title=own.title,
                    mood=MINE_MOOD,
                    duration=track_duration(own.path),
                    listen_url=f"/api/music/{quote(own.id, safe='')}/audio",
                    personal=True,
                )
            )
        return views

    @app.get("/api/music/{track_id}/audio")
    def music_audio(track_id: str) -> FileResponse:
        """Listen to a track (read-only, Range supported by ``FileResponse``). Only a catalogue id or ``mine``
        is accepted: no path comes from the request."""
        if track_id == MINE:
            path = user_music(_settings())
        elif track_id.startswith("user:"):
            own = user_track(_settings(), track_id)  # the name is compared with the folder's list, never joined
            path = own.path if own else None
        else:
            path = next((track_path(t) for t in load_catalog() if t.id == track_id), None)
        if path is None:
            raise HTTPException(404, "Musique introuvable.")
        return FileResponse(path)

    @app.get("/api/settings/folders", response_model=FoldersView)
    def settings_folders() -> FoldersView:
        """State of the user's folders of sounds and music: defined, found, how many usable files, why not."""
        return folders_view(_settings())

    @app.get("/api/clips/models", response_model=list[ClipModelView])
    def clip_models() -> list[ClipModelView]:
        return _clip_model_views(_settings())

    @app.put("/api/clips/default-model", response_model=SettingsState)
    def set_default_clip_model(body: DefaultClipModel) -> SettingsState:
        from ..core.clip_models import get_model

        try:
            get_model(_settings(), body.model)  # refuses an unknown id, with the choices
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return _merge_settings({"clips.model": body.model})

    @app.post("/api/runs/{run}/images/cast/{name}/redraw", response_model=JobView)
    def redraw_character(run: str, name: str, body: RedrawCharacter) -> Response | JobView:
        """Redraw a character's reference image now: a task that draws it again (paid, confirmed).

        The current image is set aside in the history first (never deleted), then ``resume --until cast`` draws
        the missing reference, so the stage page follows the task and shows the drawing in progress. The key frames
        that show the character are not redrawn by this task: the stage « Images » is then to be made again,
        with its own confirmation (the stages are validated one by one).
        """
        run_dir = _editable(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), "cast", name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        _busy(run, run_dir)
        settings = _settings()
        states = {view.stage: view for view in stage_states(run_dir, settings)}
        for earlier in VALIDATABLE[: VALIDATABLE.index("cast")]:
            if states[earlier].status not in ("validated", "skipped"):
                raise HTTPException(409, f"Validez d'abord « {LABELS[earlier]} ».")
        if not body.confirmed:
            return _needs_confirmation(_redraw_plan(run_dir, name))
        editing.delete_image(stem, run_dir / VISUALS_DIR)
        return _start(["resume", str(run_dir), "--until", "cast"], f"Redessiner {name}", run, run_dir)

    def _redraw_plan(run_dir: Path, name: str) -> Plan:
        from ..core.costs import estimate_images

        raw = run_files.read_script(run_dir)
        shots = [
            i + 1
            for i, scene in enumerate(raw.get("scenes") or [])
            if name in ((scene.get("shot") or {}).get("characters") or [])
        ]
        plan = Plan(action=f"redessiner {name}")
        plan.add("visuals", f"Personnage {name}", estimate_images(_settings(), 1), 1)
        if shots:
            cost = estimate_images(_settings(), len(shots))
            plan.notes.append(
                f"Les images des scènes {', '.join(map(str, shots))} qui le montrent ne sont pas redessinées "
                f"maintenant : relancez ensuite l'étape « Images » (environ {cost.usd_high:.2f} $ de plus), "
                "puis réanimez leurs clips s'il y en a."
            )
        return plan

    # ------------------------------------------------------------- keys and settings

    @app.get("/api/keychain", response_model=KeychainState)
    def keychain_state() -> KeychainState:
        return KeychainState(**asdict(keystore.status()))

    @app.post("/api/keychain/unlock", response_model=KeychainState)
    def keychain_unlock() -> KeychainState:
        return KeychainState(**asdict(keystore.unlock()))

    @app.get("/api/keys", response_model=list[KeyState])
    def keys() -> list[KeyState]:
        return _key_states()

    @app.put("/api/keys/{name}", response_model=list[KeyState])
    def set_key(name: str, body: KeyValue) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        if not body.value.strip():
            raise HTTPException(422, "Valeur vide : utilisez « Supprimer » pour retirer une clé.")
        keystore.set_key(name, body.value)
        return _key_states()

    @app.delete("/api/keys/{name}", response_model=list[KeyState])
    def delete_key(name: str) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        keystore.delete_key(name)
        return _key_states()

    @app.get("/api/settings", response_model=SettingsState)
    def get_settings() -> SettingsState:
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    @app.put("/api/settings", response_model=SettingsState)
    def put_settings(body: SettingsPayload) -> SettingsState:
        try:
            store.save_settings(body.values)
        except ValidationError as e:
            raise HTTPException(422, validation_messages(e)) from e
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    def _merge_settings(changes: dict[str, Any]) -> SettingsState:
        values = store.stored_settings_data()
        for path, value in changes.items():
            node = values
            *parents, last = path.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[last] = value
        try:
            store.save_settings(values)
        except ValidationError as e:
            raise HTTPException(422, validation_messages(e)) from e
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    @app.get("/api/settings/form", response_model=SettingsForm)
    def settings_form() -> SettingsForm:
        return build_form(_settings())

    @app.put("/api/settings/voice", response_model=SettingsState)
    def use_voice(body: VoiceChoice) -> SettingsState:
        if not body.voice_id.strip():
            raise HTTPException(422, "Identifiant de voix vide")
        return _merge_settings({"elevenlabs_voice_id": body.voice_id.strip()})

    @app.put("/api/settings/music", response_model=SettingsState)
    async def import_music(request: Request) -> SettingsState:
        """Background music, copied into the working folder (``assets/music/background.<ext>``)."""
        data = await request.body()
        if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            suffix = ".mp3"
        elif data[4:8] == b"ftyp":
            suffix = ".m4a"
        elif data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            suffix = ".wav"
        else:
            raise HTTPException(422, "Format non reconnu : importez un fichier MP3, M4A ou WAV")
        folder = require_workdir() / "assets" / "music"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("background.*"):
            old.unlink()
        (folder / f"background{suffix}").write_bytes(data)
        return _merge_settings({"assembler.music_path": f"assets/music/background{suffix}"})

    # ------------------------------------------------------------- voices

    def _voice_settings() -> Settings:
        settings = _settings()
        settings.elevenlabs_api_key = keystore.get_key("ELEVENLABS_API_KEY")
        if not settings.elevenlabs_api_key:
            raise HTTPException(409, "Saisissez d'abord votre clé ElevenLabs (Réglages › Clés API).")
        return settings

    @app.get("/api/voices", response_model=list[VoiceInfo])
    def search_voices(
        gender: Literal["male", "female"] = "male", search: str | None = None, count: int = 15
    ) -> list[VoiceInfo]:

        settings = _voice_settings()
        try:
            found = elevenlabs.search_voices(settings, gender, search or None, max(1, min(50, count)))
        except Exception as e:
            raise HTTPException(502, f"Bibliothèque ElevenLabs injoignable : {e}") from e
        keep = set(VoiceInfo.model_fields)
        return [VoiceInfo(**{k: v for k, v in voice.items() if k in keep and v is not None}) for voice in found]

    @app.post("/api/voices/add", response_model=VoiceChoice)
    def add_voice(body: AddVoice) -> VoiceChoice:

        settings = _voice_settings()
        try:
            return VoiceChoice(voice_id=elevenlabs.add_voice(settings, body.public_owner_id, body.voice_id))
        except Exception as e:
            raise HTTPException(502, f"Ajout impossible : {e}") from e

    @app.post("/api/voices/test", response_model=JobView)
    def test_voice(body: VoiceTest) -> Response | JobView:
        from ..core.costs import Estimate, elevenlabs_usd
        from ..engines.voice.voice_generator import VoiceGenerator, compose_take
        from ..engines.voice.voices import SAMPLE

        settings = _settings()
        text = (body.text or "").strip() or SAMPLE
        characters = len(compose_take([text], VoiceGenerator(settings).direction))
        if not body.confirmed:
            plan = Plan(action="test de voix")
            usd = round(elevenlabs_usd(settings, settings.voice.elevenlabs_model, characters), 4)
            estimate = Estimate(usd_low=usd, usd_high=usd, detail=settings.voice.elevenlabs_model)
            plan.add("voice", f"Extrait ElevenLabs de {characters} caractères avec vos réglages", estimate)
            return _needs_confirmation(plan)
        return _start(["voices", "--test", body.voice_id, "--text", text], "Test de voix")

    # ------------------------------------------------------------- generated music (#153)

    @app.get("/api/music/generated", response_model=MusicLibrary)
    def music_library() -> MusicLibrary:
        from ..connectors import balances
        from ..engines.sound import music_generator

        settings = _settings()
        key = keystore.get_key("ELEVENLABS_API_KEY")
        tier = balances.elevenlabs_tier(balances_api.new_session(), key, timeout=4.0) if key else ""
        folder = music_generator.music_folder(settings)
        return MusicLibrary(
            folder=str(folder) if folder else "",
            create_folder="" if folder else str(music_generator.default_folder()),
            musics=[
                GeneratedMusicView(
                    id=m.id,
                    name=m.name,
                    title=m.title,
                    seconds=m.seconds,
                    prompt=m.prompt,
                    listen_url=f"/api/music/{quote(m.id, safe='')}/audio",
                )
                for m in music_generator.list_kept(settings)
            ],
            tier=tier,
            unavailable=elevenlabs.NO_FREE_TIER if tier == elevenlabs.FREE_TIER else "",
            licence=music_generator.LICENCE_NOTE,
            prompts=music_generator.PROMPTS,
            default_seconds=settings.music.default_seconds,
            min_seconds=music_generator.MIN_SECONDS,
            max_seconds=music_generator.MAX_SECONDS,
            model=settings.music.model,
            models=list(music_generator.MODELS),
        )

    @app.post("/api/music/generated/generate", response_model=JobView)
    def music_generate(body: MusicGenerate) -> Response | JobView:
        from ..core.costs import estimate_music
        from ..engines.sound import music_generator

        settings = _voice_settings()
        try:
            music_generator.check_request(body.seconds, body.prompt, body.model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(job.command[:1] == ["music"] for job in ctx.jobs.running()):
            raise HTTPException(409, "Une musique est déjà en cours de génération : attendez la fin.")
        if not body.confirmed:
            plan = Plan(action="génération d'une musique")
            plan.add(
                "music",
                f"Musique instrumentale de {body.seconds} s avec Eleven Music",
                estimate_music(settings, body.seconds, body.model),
            )
            return _needs_confirmation(plan)
        args = ["music", "--generate", body.prompt.strip(), "--seconds", str(body.seconds), "--yes"]
        if body.model:
            args += ["--model", body.model]
        return _start(args, "Générer une musique")

    @app.get("/api/music/generated/samples/{name}")
    def music_sample(name: str) -> FileResponse:
        folder = (require_workdir() / "output" / "musiques").resolve()
        target = (folder / name).resolve()
        if "/" in name or not name.endswith(".mp3") or not target.is_relative_to(folder) or not target.is_file():
            raise HTTPException(404, "Essai introuvable")
        return FileResponse(target, headers={"Cache-Control": "no-store"})

    @app.post("/api/music/generated/keep", response_model=MusicLibrary)
    def music_keep(body: MusicKeep) -> MusicLibrary:
        from ..engines.sound import music_generator

        settings = _settings()
        try:
            missing = music_generator.music_folder(settings) is None
            folder = music_generator.default_folder() if missing else None
            music_generator.keep_music(settings, body.sample, body.title, folder)
            if folder is not None:  # written only once a music is really there: the app chose this folder
                _merge_settings({"assembler.music_folder": str(folder)})
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        except (ValueError, RuntimeError, OSError) as e:
            raise HTTPException(422, str(e)) from e
        return music_library()

    @app.post("/api/music/generated/remove", response_model=MusicLibrary)
    def music_remove(body: MusicRemove) -> MusicLibrary:
        from ..engines.sound import music_generator

        try:
            music_generator.remove_music(_settings(), body.name)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        return music_library()

    @app.get("/api/voices/samples/{name}")
    def voice_sample(name: str) -> FileResponse:
        folder = (require_workdir() / "output" / "voix").resolve()
        target = (folder / name).resolve()
        if not name.endswith(".mp3") or not target.is_relative_to(folder) or not target.is_file():
            raise HTTPException(404, "Extrait introuvable")
        return FileResponse(target, headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------- publication (assisted: Louis posts by hand)

    @app.get("/api/runs/{run}/publish", response_model=PublishKit)
    def publish_kit(run: str) -> PublishKit:
        """The texts to paste, the page to open and the reminders of each platform, and the cover proposed."""
        run_dir = _run(run)
        return preview(run_dir, build_detail(run_dir, _settings()))

    @app.post("/api/runs/{run}/published/{platform}", response_model=PublishKit)
    def mark_published_route(
        run: str, platform: Literal["youtube", "tiktok", "instagram"], body: PublishedMark
    ) -> PublishKit:
        """« Marquer comme publiée », with the link of the post when Louis pastes it (checked against the domain)."""
        run_dir = _run(run)
        try:
            mark_published(run_dir, platform, body.url)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return preview(run_dir, build_detail(run_dir, _settings()))

    @app.delete("/api/runs/{run}/published/{platform}", response_model=PublishKit)
    def unmark_published_route(run: str, platform: Literal["youtube", "tiktok", "instagram"]) -> PublishKit:
        """« Annuler » : retire la marque (une erreur de clic)."""
        run_dir = _run(run)
        try:
            unmark_published(run_dir, platform)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return preview(run_dir, build_detail(run_dir, _settings()))

    @app.put("/api/runs/{run}/cover", response_model=CoverResult)
    def make_cover(run: str, body: CoverChoice) -> CoverResult:
        """Save the choices and make ``cover.png``. Free. The background, when it is to be made again, is a task."""
        run_dir = _editable(run)
        job = None
        try:
            script = run_files.read_script(run_dir)
            with run_lock(run_dir, "cover"):
                choices = cover_data.Choices(**body.model_dump(), made=cover.read_choices(run_dir).made)
                cover.scene_of(run_dir, script, choices)
                cover.save_choices(run_dir, choices)
                ready = cover_data.read_background(run_dir, cover.background_key(run_dir, script, choices)) is not None
                if ready:
                    cover.compose(run_dir, script, choices)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        if not ready:
            job = _start(["thumbnail", str(run_dir)], "Préparer la miniature", run, run_dir)
        return CoverResult(kit=preview(run_dir, build_detail(run_dir, _settings())), job=job)

    @app.post("/api/clipboard", response_model=Done)
    def clipboard(body: ClipboardText) -> Done:
        """Copy a text with ``pbcopy`` (``clipboard.copy_to_clipboard``: UTF-8, checked, never logged).

        ``navigator.clipboard`` is not guaranteed in the window of the app (WKWebView): the front tries this first.
        Outside macOS (CI, ``--browser``) the copy is left to the browser."""
        if sys.platform != "darwin":
            return Done(done=False, detail="La copie se fait dans le navigateur.")
        if not copy_to_clipboard(body.text):
            return Done(done=False, detail="pbcopy a échoué : la copie se fait dans le navigateur.")
        return Done()

    @app.post("/api/open-url", response_model=Done)
    def open_url(body: OpenUrl) -> Done:
        """Open a page in the default browser: only the upload pages and the links recorded for a publication."""
        links: list[str] = []
        if body.run:
            try:
                links = [p.url for p in RunState.load(_run(body.run)).published.values() if p.url]
            except HTTPException:
                links = []
        if not allowed_to_open(body.url, links):
            raise HTTPException(422, "Cette adresse ne peut pas être ouverte depuis l'application.")
        if webbrowser.open(body.url.strip()):
            return Done()
        return Done(done=False, detail="Le navigateur n'a pas pu être ouvert : ouvrez la page vous-même.")

    @app.post("/api/runs/{run}/reveal", response_model=Done)
    def reveal_file(run: str, body: RevealRequest) -> Done:
        """Show the video (or the cover) in the Finder (``open -R``), to drag it into the upload page."""
        run_dir = _run(run)
        target = (run_dir / (FINAL if body.file == "final" else COVER)).resolve()
        if not target.is_relative_to(run_dir.resolve()) or not target.is_file():
            raise HTTPException(404, "Fichier introuvable : assemblez la vidéo (ou choisissez la couverture) d'abord.")
        if sys.platform != "darwin":
            return Done(done=False, detail=f"Le fichier est dans le dossier : {target.parent}")
        try:
            subprocess.run(["open", "-R", str(target)], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return Done(done=False, detail=f"Le Finder n'a pas pu s'ouvrir. Le fichier est dans : {target.parent}")
        return Done()

    @app.get("/api/install", response_model=list[Check])
    def install() -> list[Check]:
        try:
            settings = store.load_settings_for_app()
        except ValueError:
            settings = Settings()
        try:
            status = keystore.key_status()
            keychain = None
        except keystore.KeychainUnavailableError as e:
            status, keychain = {}, Check(id="keychain", label="Trousseau macOS", level="error", detail=str(e))
        checks = installation_report(settings, status, current_workdir())
        return [keychain, *checks] if keychain else checks

    # ------------------------------------------------------------- costs

    @app.get("/api/costs", response_model=CostsReport)
    def costs(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> CostsReport:
        return report(require_workdir(), _settings(), start=start, end=end, run=run, service=service, step=step)

    @app.get("/api/costs/monthly", response_model=MonthlyCosts)
    def costs_monthly(year: int | None = None) -> MonthlyCosts:
        """Spend per month and service over a calendar year, in euros (local files only, no network)."""
        return monthly(require_workdir(), _settings(), year)

    @app.get("/api/costs.csv", response_class=PlainTextResponse)
    def costs_csv(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> PlainTextResponse:
        settings = _settings()
        data = report(require_workdir(), settings, start=start, end=end, run=run, service=service, step=step)
        return PlainTextResponse(
            "\ufeff" + to_csv(data.entries, settings.pricing.usd_to_eur),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="couts-video-generator.csv"'},
        )

    app.state.models = ModelDownloader()
    models_api.register(app, app.state.models)
    update_api.register(app, updater, keystore.confirm_started)

    # ------------------------------------------------------------- front

    @app.get("/{full_path:path}", include_in_schema=False)
    def front(full_path: str) -> Response:
        if full_path.startswith("api/"):
            raise HTTPException(404, "Route inconnue")
        dist = ctx.frontend.resolve()
        target = (dist / full_path).resolve()
        if full_path and target.is_relative_to(dist) and target.is_file():
            return FileResponse(target)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-store"})
        return HTMLResponse(
            "<h1>Interface non compilée</h1><p>Lancez <code>npm ci && npm run build</code> dans "
            "<code>frontend/</code>, puis rechargez.</p>",
            status_code=503,
        )

    return app
