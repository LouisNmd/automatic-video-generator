"""Persistent state of a run (``manifest.json``).

Every file of a run lives in its own folder and is referenced by a fixed,
relative name, so a run folder can be moved or renamed freely. The manifest
only records what happened to each step.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from .config import Settings, with_duration
from .text import slugify

STEPS = ("script", "factcheck", "voice", "visuals", "captions", "clips", "assemble")
StepStatus = Literal["pending", "done", "failed"]

#: Human validation stages, in order (app stepper, ``validate`` command). Not the same as :data:`STEPS`:
#: ``captions`` belongs to ``voice``, ``visuals`` is split into ``cast`` and ``keyframes``, and ``publish``
#: has no validation of its own (the confirmed publication is the validation).
STAGES = ("script", "factcheck", "hook", "voice", "mood", "cast", "keyframes", "clips", "assemble", "publish")

# Fixed file names inside a run folder.
MANIFEST = "manifest.json"
SCRIPT = "script.json"
SCRIPT_ORIGINAL = "script.original.json"
FACTCHECK = "factcheck.json"
FACTCHECK_REPORT = "factcheck.md"
HOOK = "hook.json"  # the hook engine's candidates, refusals and finalists (#188; the script is never changed by it)
DRAFT_SCRIPT = "script.draft.json"  # before the style pass (#369), to compare; an input of nothing
REVIEW = "review.json"  # the last « naive viewer » reading of the script (not an input of any stage)
VOICE = "voice.mp3"
VOICE_DIR = "voice"
TIMELINE = "timeline.json"
#: The background sounds of the scenes (#276).
AMBIENCE = "ambiance/index.json"
VISUALS_DIR = "visuals"
CLIPS_DIR = "clips"
CAPTIONS = "captions.ass"
FINAL = "final.mp4"
ASSEMBLY = "assembly.json"  # the choices of the Montage stage (music, pauses)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class StepRecord(BaseModel):
    status: StepStatus = "pending"
    updated_at: str | None = None
    error: str | None = None
    #: Short human-readable summary ("8 scènes réutilisées, 1 régénérée"...).
    detail: str | None = None


class Validation(BaseModel):
    """A stage the user validated: what it looked like at that moment.

    ``fingerprint`` identifies the stage's own output, ``inputs`` the fingerprints of the stages it
    depends on. A stage becomes « à revalider » only when one of them differs from what was validated.
    """

    at: str = Field(default_factory=_now)
    fingerprint: str
    inputs: dict[str, str] = Field(default_factory=dict)
    #: Made by ``validate --force`` (#352): it holds whatever the cache rules say, until a fingerprint changes.
    forced: bool = False
    #: Made by an all-in-one run (#527): it lets the next stage start, but nobody has reviewed it.
    auto: bool = False


class Publication(BaseModel):
    platform: str
    at: str = Field(default_factory=_now)
    id: str = ""
    url: str = ""
    status: str = ""
    #: How it was published: ``"manual"`` (posted by hand). Empty for a publication made by the old API upload.
    method: str = ""
    #: The text posted held the block « Sources » (#503). False for the publications made before it.
    sources: bool = False


#: Longest context accepted with a topic (characters): it goes into every script prompt.
BRIEF_MAX_LENGTH = 1000


#: Longest angle and context of a video (#438), shown on the page before they are reached.
ANGLE_MAX_LENGTH = 500
CONTEXT_MAX_LENGTH = 1500


def check_angle(angle: str, context: str) -> tuple[str, str]:
    """Strip both and refuse one that is too long (French message)."""
    angle, context = angle.strip(), context.strip()
    for label, text, limit in (("L'angle", angle, ANGLE_MAX_LENGTH), ("Le contexte", context, CONTEXT_MAX_LENGTH)):
        if len(text) > limit:
            raise ValueError(
                f"{label} est trop long ({len(text)} caractères) : {limit} caractères au maximum. Raccourcissez-le."
            )
    return angle, context


def check_brief(brief: str) -> str:
    """Strip ``brief`` and refuse one that is too long (French message)."""
    brief = brief.strip()
    if len(brief) > BRIEF_MAX_LENGTH:
        raise ValueError(
            f"L'angle ou le contexte est trop long ({len(brief)} caractères) : "
            f"{BRIEF_MAX_LENGTH} caractères au maximum. Raccourcissez-le."
        )
    return brief


def effective_duration(state: RunState | None, settings: Settings) -> tuple[int, int]:
    """The duration aimed at for a run: its own when it has one, else the settings' (the only place that decides)."""
    if state is not None and state.target_duration is not None:
        return state.target_duration
    low, high = settings.project.target_duration_seconds
    return low, high


def run_settings(state: RunState | None, settings: Settings) -> Settings:
    """``settings`` with the duration (and the scene count that follows it) of this run, if it has its own."""
    return with_duration(settings, state.target_duration if state is not None else None)


def settings_of_run(run_dir: Path, settings: Settings) -> Settings:
    """``run_settings`` of the manifest of ``run_dir``; the settings as they are when it is missing or unreadable."""
    try:
        return run_settings(RunState.load(run_dir), settings)
    except (OSError, ValueError):
        return settings


class RunState(BaseModel):
    topic: str
    #: Duration of this video [min, max] in seconds; None = the one of the settings (``project``).
    target_duration: tuple[int, int] | None = None
    #: Free context given with the topic (angle to follow); reused at every script (re)generation.
    brief: str = ""
    #: Working name of the video, how to tell the story, what to know about it and the emotion aimed at (#438).
    #: All optional; ``brief`` is kept for the videos made before.
    title: str = ""
    angle: str = ""
    context: str = ""
    emotion: str = ""
    created_at: str = Field(default_factory=_now)
    steps: dict[str, StepRecord] = Field(default_factory=lambda: {name: StepRecord() for name in STEPS})
    published: dict[str, Publication] = Field(default_factory=dict)
    #: Validated stages (``STAGES``). A run without validations is simply « nothing validated yet ».
    validations: dict[str, Validation] = Field(default_factory=dict)
    #: ``validate <run> assemble --force`` before the video exists: the lock due to the scenes is lifted while the
    #: voice, the key frames and the clips stay as they were (#352).
    forced_unlock: Validation | None = None
    #: Validations scene by scene (#160): ``{"<index>": {"image"|"animation"|"montage": Validation}}``. Additive:
    #: a run without it keeps the validations of its stages, nothing is migrated.
    scene_validations: dict[str, dict[str, Validation]] = Field(default_factory=dict)
    #: The version of the app that assembled the video (#187), for the bug report. Empty before this field existed.
    app_version: str = ""
    #: Fingerprint of the edit choices (music, pauses, sounds, captions, edit settings) the final video was
    #: assembled with (#230): when it differs from the current one, the video is « to reassemble ». Empty before
    #: this field existed.
    edit_fingerprint: str = ""
    #: What the final video shows and plays (#504): ``{"scenes": [hash per scene], "voice": hash}``. None before this
    #: field existed.
    assembled: dict[str, Any] | None = None

    def model_post_init(self, __context: object) -> None:
        # Runs created by an older version may miss newer steps.
        for name in STEPS:
            self.steps.setdefault(name, StepRecord())

    @classmethod
    def load(cls, run_dir: Path) -> RunState:
        path = run_dir / MANIFEST
        if not path.exists():
            raise FileNotFoundError(f"{path} introuvable : ce dossier n'est pas un run (lancez d'abord generate)")
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def save(self, run_dir: Path) -> None:
        (run_dir / MANIFEST).write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def mark(self, step: str, status: StepStatus, *, detail: str | None = None, error: str | None = None) -> None:
        self.steps[step] = StepRecord(status=status, updated_at=_now(), detail=detail, error=error)


def create_run_directory(base_dir: Path, topic: str) -> Path:
    """Create a new, never reused, run directory ``{timestamp}_{slug}``."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{timestamp}_{slugify(topic) or 'video'}"
    run_dir = base_dir / name
    suffix = 2
    while run_dir.exists():
        run_dir = base_dir / f"{name}-{suffix}"
        suffix += 1
    run_dir.mkdir(parents=True)
    logger.info(f"Created run directory: {run_dir}")
    return run_dir
