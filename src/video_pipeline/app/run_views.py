"""The shape of what the run page shows (the API models of ``GET /api/runs/{run}``)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..engines.images.archive.records import Record as ArchiveRecord
from ..engines.script.scene_structure import SceneStructure
from ..engines.script.script_rewrite import Rewrite
from ..workflow.editing import ScriptCheck
from ..workflow.quality import SOURCES_URL
from ..workflow.readiness import Readiness
from ..workflow.scene_validation import ScenePartState
from ..workflow.validation import StageState
from .auto_view import AutoView
from .layers_review import ReviewItem
from .runs import PublicationSummary, StepSummary


class Media(BaseModel):
    """A file of the run: path relative to the run folder, and a version that changes with the file."""

    path: str
    version: str


class Word(BaseModel):
    text: str
    start: float
    end: float


class ShotView(BaseModel):
    frame: str = ""
    motion: str = ""
    camera: str = ""
    light: str = ""
    characters: list[str] = Field(default_factory=list)
    #: The French of ``frame`` and ``motion`` as they read now, when known (#466).
    frame_fr: str | None = None
    motion_fr: str | None = None


class ClipView(BaseModel):
    media: Media | None = None
    status: str = "missing"  # pending / done / manual / missing
    duration: float | None = None
    requested: int | None = None
    task_id: str | None = None
    provider: str | None = None
    #: Id of the animation model that made the clip (``clip_models``). Clips made before the catalogue were MAGI-2.
    model: str | None = None
    #: French warning (never blocking): the hook's clip hardly moves in its first second (#110). Scene 0 only.
    warning: str | None = None


class ImageVersion(BaseModel):
    """An image set aside when it was replaced (#238); going back to it is free."""

    id: str
    image: Media
    #: ``generated``, ``composed`` or ``manuel`` (dropped by hand).
    kind: str
    date: str = ""
    prompt: str | None = None


class SceneView(BaseModel):
    index: int
    text: str
    beat: str | None = None
    shot: ShotView | None = None
    claims: list[str] = Field(default_factory=list)
    #: How the voice says it (#499): ``neutral`` or an id of ``RunDetail.deliveries``.
    delivery: str = "neutral"
    #: The key word of the scene, if it has one (coloured in the captions, underlined by a zoom and a sound).
    emphasis: str | None = None
    image: Media | None = None
    #: "generated", "manual" (dropped by hand) or "missing".
    image_kind: str = "missing"
    #: The images this one replaced, newest first (#238).
    versions: list[ImageVersion] = Field(default_factory=list)
    prompt: str | None = None
    #: Prompts written by the user in the app; None = the generated prompt is used.
    image_prompt: str | None = None
    motion_prompt: str | None = None
    #: The generated prompts: the starting text of the editor, and what « revenir au prompt généré » gives back.
    image_prompt_default: str | None = None
    motion_prompt_default: str | None = None
    start: float | None = None
    duration: float | None = None
    words: list[Word] = Field(default_factory=list)
    clip: ClipView = Field(default_factory=ClipView)
    #: The archive picture the scene shows (#305), with what its credit says.
    archive: ArchiveRecord | None = None
    #: Whether this scene is animated by ``animate`` (the run's clip selection; True when there is none).
    selected: bool = True
    #: State of the three parts of the scene (``image``, ``animation``, ``montage``), see ``scene_validation``.
    states: dict[str, ScenePartState] = Field(default_factory=dict)
    #: The scene that opens after this one is validated (0-based), None when it is the last one left (#234).
    next_after: int | None = None
    #: What the scene cost (USD), in total and by step (``visuals``, ``clips``…); None when nothing was billed.
    cost_usd: float | None = None
    cost_by_step: dict[str, float] = Field(default_factory=dict)
    #: The animation model and the seconds chosen for this scene; None = the default (#161).
    clip_model_choice: str | None = None
    clip_duration_choice: int | None = None
    #: The preview of the scene alone (video + voice, no music), when one was made (#162).
    preview: Media | None = None
    #: The preview is older than what the scene shows or says now: it is not to be shown (#288).
    preview_stale: bool = False
    #: What the last 2D render of the scene had to say (« rien à animer »), in French (#380).
    render_notes: list[str] = Field(default_factory=list)
    #: Whether the « Animation » block (paid AI clip) concerns this scene: only in the « Clip IA » mode of the 2D
    #: panel, or when a clip of the selection exists (it wins over the drawing), or for a script made before the 2D
    #: engine (no staging: the clip is its only animation).
    animation_shown: bool = True


class CastView(BaseModel):
    id: str
    name: str = ""
    real_person: bool = False
    look: str = ""
    look_fr: str | None = None
    image: Media | None = None
    image_kind: str = "missing"
    versions: list[ImageVersion] = Field(default_factory=list)
    prompt: str | None = None


class SourceView(BaseModel):
    title: str
    url: str


class ClaimView(BaseModel):
    scene: int
    claim: str
    verdict: str
    verdict_label: str
    explanation: str = ""
    correction: str = ""
    sources: list[SourceView] = Field(default_factory=list)


class FactcheckView(BaseModel):
    checks: list[ClaimView]
    accepted_by_user: bool = False
    #: The script changed since this check: it will run again at the next "Reprendre".
    outdated: bool = False
    false_count: int = 0
    doubtful_count: int = 0
    #: Scenes (0-based) with a false, doubtful or unverified claim: the ones the small editor may correct.
    editable_scenes: list[int] = Field(default_factory=list)
    #: Scenes whose text or claims changed since the check (no network): they are checked again on demand.
    changed_scenes: list[int] = Field(default_factory=list)
    #: Highest estimate (USD) of checking the changed scenes again; None when there is nothing to check.
    recheck_usd: float | None = None


class EssentialView(BaseModel):
    """One piece of information the viewer must understand, and the scenes (0-based) that say it."""

    fact: str
    scenes: list[int] = Field(default_factory=list)


class PlanView(BaseModel):
    """One of the four ideas of the script (« Construction », #502)."""

    label: str
    sentence: str
    #: 0-based, like everywhere.
    scenes: list[int] = Field(default_factory=list)
    warning: str | None = None


class FitView(BaseModel):
    """Claude's judgement of the subject against the duration asked (``Script.fit``)."""

    needed_seconds: list[int]
    verdict: str
    reason: str
    #: The suggested duration, rounded to multiples of 5 s inside the allowed bounds (what « Réécrire en X s » uses).
    suggested: list[int]


class ReviewIssueView(BaseModel):
    scene: int
    kind: str
    kind_label: str
    explanation: str
    suggestion: str


class ReviewView(BaseModel):
    """The last « naive viewer » reading of the script (``review.json``)."""

    summary: str
    issues: list[ReviewIssueView] = Field(default_factory=list)
    #: Planned information the reader did not get from the voice alone.
    missed: list[str] = Field(default_factory=list)
    clear: bool = False
    #: The script was rewritten once after a first reading.
    rewritten: bool = False
    #: A spoken text changed since the reading: it says nothing about the script as it is now.
    outdated: bool = False


class QualityWarningView(BaseModel):
    """One warning of the « Qualité » panel (#120): never blocking, with the row of the registry that sources it."""

    stage: str
    rule: str
    message: str
    scene: int | None = None
    #: ``watch`` (« à regarder ») or ``blocking`` (a failed step, a claim judged false): the stage shows it too (#228).
    level: str = "watch"
    #: The registry page (``docs/attention-sources.md``), opened in the browser; empty for a blocking item (no rule).
    url: str = SOURCES_URL


class FixView(BaseModel):
    scene: int
    before: str
    after: str
    kind: str
    reason: str
    #: It cannot be heard: the voice can be kept (#302).
    silent: bool


class ProofreadingView(BaseModel):
    fixes: list[FixView] = Field(default_factory=list)
    #: The texts changed since the reading.
    outdated: bool = False


class DeliveryChoice(BaseModel):
    id: str
    label: str


class ArchiveUse(BaseModel):
    """A scene that shows an archive picture, and when in the video (#506)."""

    scene: int
    #: « 0:18 à 0:23 », empty without a voice.
    times: str = ""


class RunDetail(BaseModel):
    id: str
    #: The French of ``setting``, when known (#466).
    setting_fr: str | None = None
    topic: str = ""
    #: Angle asked with the topic, if any.
    brief: str = ""
    angle: str = ""
    context: str = ""
    created_at: str | None = None
    title: str | None = None
    description: str | None = None
    hashtags: list[str] = Field(default_factory=list)
    #: A search for hooks exists and nothing was chosen yet: the bar must not invite to pay again (#464).
    hook_to_choose: bool = False
    #: The archive pictures are offered on the scenes (#305).
    archive_enabled: bool = False
    archive_uses: list[ArchiveUse] = Field(default_factory=list)
    #: The scenes that hold every archive the video may have; empty while one more may be chosen.
    archive_blockers: list[int] = Field(default_factory=list)
    #: Whether scenes may be added, removed or moved (#300), and what each one allows.
    structure: SceneStructure | None = None
    #: The intonations a scene may have (#499), and whether the voice in use plays them.
    deliveries: list[DeliveryChoice] = Field(default_factory=list)
    delivery_supported: bool = True
    #: Time and place of the story, and the palette ("warm" / "cold"), as the script has them.
    setting: str | None = None
    palette: str | None = None
    #: The emotion the video aims at (``awe`` / ``surprise`` / ``tension``); None for an older script (#114).
    emotion: str | None = None
    steps: dict[str, StepSummary] = Field(default_factory=dict)
    #: The validation stages, in order, with their state (the app's stepper).
    stages: list[StageState] = Field(default_factory=list)
    published: list[PublicationSummary] = Field(default_factory=list)
    locked: bool = False
    cost_usd: float | None = None
    #: Changes when any index of the run changes (the front reloads media then).
    version: str = ""
    duration: float | None = None
    #: The duration aimed at [min, max] (the video's own one, else the settings').
    target_duration: list[int] = Field(default_factory=list)
    #: True when this video has its own duration (chosen at creation or by « Réécrire en X s »).
    own_duration: bool = False
    #: The judgement of the subject against that duration, written with the script; None for an older script.
    fit: FitView | None = None
    #: Longest scene and hook, in spoken words (the limits of ``validate_script``), to highlight the scenes over them.
    max_scene_words: int = 0
    max_hook_words: int = 0
    #: Rules of a good short that the script does not meet, and its estimated spoken duration (same function as
    #: ``POST /api/runs/{run}/script/check``, no network). None without a readable script.
    script_check: ScriptCheck | None = None
    #: Caption groups read faster than ``captions.max_cps`` (French lines, never blocking): shown at the Voix and
    #: Montage stages. Empty without a timeline.
    reading_warnings: list[str] = Field(default_factory=list)
    #: What the viewer must have understood (written by Claude before the scenes); empty for an older script.
    essentials: list[EssentialView] = Field(default_factory=list)
    #: The four ideas after the hook (#502); empty for an older script.
    plan: list[PlanView] = Field(default_factory=list)
    #: The last reading of the script as a viewer; None before any reading (older runs, reading switched off).
    review: ReviewView | None = None
    proofreading: ProofreadingView | None = None
    #: The proposed rewrite (#299), only the scenes whose text is still the one it was made from.
    rewrite: Rewrite | None = None
    #: The warnings of every existing check, by stage (#120). Never blocking: the person decides.
    quality: list[QualityWarningView] = Field(default_factory=list)
    #: "elevenlabs" or "edge-tts" (fallback): the engine really used.
    voice_engine: str | None = None
    voice: Media | None = None
    final: Media | None = None
    caption: str | None = None
    cast: list[CastView] = Field(default_factory=list)
    scenes: list[SceneView] = Field(default_factory=list)
    #: The « Dessins à vérifier » of the 2D engine (#275): drawings the check refused and that were kept all the same.
    layers_review: list[ReviewItem] = Field(default_factory=list)
    factcheck: FactcheckView | None = None
    #: True when a choice of the Montage (music, sounds, captions, edit settings) changed after the video
    #: was assembled: « Réassembler » becomes the main action (#230). False for a video assembled before the
    #: fingerprint was recorded (nothing is known, nothing is claimed).
    assembly_outdated: bool = False
    #: Scenes whose picture changed since the assembly, and why it is to reassemble (#504).
    outdated_scenes: list[int] = []
    outdated_reason: str | None = None
    #: The video was made by the montage removed by #517: assembling it again uses the diagram.
    old_montage: bool = False
    #: The scenes an assembly would show without their picture or clip up to date (0-based, #481).
    readiness: Readiness = Field(default_factory=Readiness)
    #: What the run does not have yet, in French.
    missing: list[str] = Field(default_factory=list)
    #: Files that could not be read, in French.
    problems: list[str] = Field(default_factory=list)
    #: The all-in-one run of this video, while there is something to say about it (#528).
    auto: AutoView | None = None
    #: « Terminer d'une traite » or « Reprendre d'une traite », None once assembled or while a task runs.
    finish_label: str | None = None
