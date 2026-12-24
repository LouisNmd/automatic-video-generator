"""Everything the run page shows, gathered from the files of one run (read only).

Every file is optional: a run made by an older version (no clips, no cast, a
script from before the cartoon format) or a run stopped half-way is shown with
what it has, and ``missing`` says what is not there yet. Nothing here raises
for a missing or broken file.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..core import run_state as rs
from ..core.config import Settings, round_duration
from ..core.hashing import sha256_file
from ..core.run_files import CREDITS, load_script, scene_image
from ..core.run_lock import is_locked
from ..core.script_models import Script
from ..core.timeline import Timeline
from ..engines.clips.clip_motion import hook_motion_warning
from ..engines.factcheck.fact_checker import VERDICT_LABELS
from ..engines.images.archive import records
from ..engines.images.archive.records import Record as ArchiveRecord
from ..engines.images.image_texts import PROPOSALS, TRANSLATIONS
from ..engines.images.visuals import CAST_DIR, history
from ..engines.images.visuals import INDEX as VISUALS_INDEX
from ..engines.images.visuals.models import MANUAL
from ..engines.images.visuals.prompts import generated_keyframe_prompt, generated_motion_prompt
from ..engines.montage.captions import reading_speed
from ..engines.montage.preview_state import PreviewState
from ..engines.publishing.base import normalize_hashtags
from ..engines.script.proofreader import PROOFREADING, ProofreadingRecord, refusal, texts_hash
from ..engines.script.scene_structure import SceneStructure, structure
from ..engines.script.script_rewrite import REWRITE, Rewrite, apply_rewrite
from ..engines.sound.ambience import short_sounds
from ..engines.voice.silent_edits import silent_equivalent
from ..engines.voice.silent_voice import voice_impact
from ..workflow.editing import ScriptCheck, check_script
from ..workflow.quality import SOURCES_URL, QualityWarning, collect
from ..workflow.scene_actions import next_scene_to_validate
from ..workflow.scene_validation import ScenePartState, costs_by_scene, scene_states
from ..workflow.validation import StageState, for_screen, screen_label, stage_states
from .costs_report import run_total
from .layers_review import ReviewItem, layers_review
from .runs import PublicationSummary, StepSummary

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
_CLIP_SUFFIXES = (".mp4", ".mov", ".webm")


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


def _shot_view(shot: dict[str, Any]) -> ShotView:
    """The shot of a scene as the page shows it; an ``action`` from before the split is its frame."""
    frame = str(shot.get("frame") or shot.get("action") or "")
    return ShotView(
        frame=frame,
        motion=str(shot.get("motion") or ""),
        camera=str(shot.get("camera") or ""),
        light=str(shot.get("light") or ""),
        characters=[str(c) for c in shot.get("characters") or []],
    )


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


def _versions(run_dir: Path, visuals_dir: Path, stem: Path) -> list[ImageVersion]:
    """The versions of an image, newest first (empty for a run made before the history)."""
    out: list[ImageVersion] = []
    for v in history.versions(visuals_dir, stem):
        shown = media(run_dir, visuals_dir / v.file)
        if shown is not None:
            out.append(ImageVersion(id=v.id, image=shown, kind=v.kind, date=v.date, prompt=v.prompt or None))
    return out


class SceneView(BaseModel):
    index: int
    text: str
    beat: str | None = None
    shot: ShotView | None = None
    claims: list[str] = Field(default_factory=list)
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


class RunDetail(BaseModel):
    id: str
    topic: str = ""
    #: Angle asked with the topic, if any.
    brief: str = ""
    angle: str = ""
    context: str = ""
    created_at: str | None = None
    title: str | None = None
    description: str | None = None
    hashtags: list[str] = Field(default_factory=list)
    #: The archive pictures are offered on the scenes (#305).
    archive_enabled: bool = False
    #: Whether scenes may be added, removed or moved (#300), and what each one allows.
    structure: SceneStructure | None = None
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
    #: True when a choice of the Montage (music, flashes, sounds, captions, edit settings) changed after the video
    #: was assembled: « Réassembler » becomes the main action (#230). False for a video assembled before the
    #: fingerprint was recorded (nothing is known, nothing is claimed).
    assembly_outdated: bool = False
    #: What the run does not have yet, in French.
    missing: list[str] = Field(default_factory=list)
    #: Files that could not be read, in French.
    problems: list[str] = Field(default_factory=list)


def _json(path: Path, problems: list[str]) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        problems.append(f"{path.name} illisible : {e}")
        return None


def _animation_shown(run_dir: Path, index: int, raw: dict[str, Any], scene: SceneView) -> bool:
    """Whether the paid clip settings of a scene are shown (see ``SceneView.animation_shown``)."""
    from ..core.scene2d_choices import choice_of

    if not raw.get("staging"):
        return True
    if choice_of(run_dir / rs.VISUALS_DIR, index).mode == "clip":
        return True
    return scene.selected and (scene.clip.media is not None or scene.clip.status == "pending")


def media(run_dir: Path, path: Path | None) -> Media | None:
    if path is None or not path.is_file():
        return None
    stat = path.stat()
    return Media(path=path.relative_to(run_dir).as_posix(), version=f"{stat.st_mtime_ns:x}-{stat.st_size:x}")


def run_version(run_dir: Path) -> str:
    """Fingerprint of the run's indexes and main files (sha256 of their sizes and dates)."""
    digest = hashlib.sha256()
    for name in (
        rs.MANIFEST,
        rs.SCRIPT,
        rs.FACTCHECK,
        rs.TIMELINE,
        rs.AMBIENCE,
        rs.FINAL,
        rs.VOICE,
        f"{rs.VISUALS_DIR}/{VISUALS_INDEX}",
        f"{rs.CLIPS_DIR}/index.json",
        PROPOSALS,
        f"{rs.VISUALS_DIR}/{TRANSLATIONS}",
        f"{rs.VISUALS_DIR}/layers/index.json",
    ):
        path = run_dir / name
        if path.exists():
            stat = path.stat()
            digest.update(f"{name}:{stat.st_mtime_ns}:{stat.st_size};".encode())
    return digest.hexdigest()[:16]


def _find(folder: Path, stem: str, suffixes: tuple[str, ...]) -> Path | None:
    return next((folder / f"{stem}{s}" for s in suffixes if (folder / f"{stem}{s}").is_file()), None)


def _caption(run_dir: Path, script: dict[str, Any]) -> str:
    from ..engines.publishing.base import PostContent

    credits = (run_dir / CREDITS).read_text(encoding="utf-8") if (run_dir / CREDITS).exists() else ""
    content = PostContent(
        video_path=run_dir / rs.FINAL,
        title=str(script.get("title") or ""),
        description=str(script.get("description") or ""),
        hashtags=normalize_hashtags([str(tag) for tag in script.get("hashtags") or []]),
        ai_images="générée" in credits and "par IA" in credits,
        ai_clips="Animations générées par IA" in credits,
    )
    return content.caption


def _scripted(script: dict[str, Any]) -> Script | None:
    """The script as a model, or None when it is not valid (an old or hand-broken script still opens)."""
    try:
        return load_script(script)
    except ValueError:
        return None


def _fit_view(raw: object) -> FitView | None:
    """The ``fit`` of a script, tolerant: anything unreadable is simply « no judgement »."""
    if not isinstance(raw, dict):
        return None
    needed = raw.get("needed_seconds")
    if not (isinstance(needed, list) and len(needed) == 2 and all(isinstance(n, int) for n in needed)):
        return None
    return FitView(
        needed_seconds=needed,
        verdict=str(raw.get("verdict", "ok")),
        reason=str(raw.get("reason", "")),
        suggested=list(round_duration(needed)),
    )


def _proofreading_view(run_dir: Path, script: dict[str, Any]) -> ProofreadingView | None:
    """``proofreading.json``: only the proposals that still apply to the texts as they are."""
    record = ProofreadingRecord.load(run_dir / PROOFREADING)
    if record is None:
        return None
    fixes = []
    for fix in record.fixes:
        if refusal(script, fix) is None:
            text = str(script["scenes"][fix.scene].get("text", ""))
            silent = silent_equivalent(text, text.replace(fix.before, fix.after, 1))
            fixes.append(FixView(**fix.model_dump(), silent=silent))
    return ProofreadingView(fixes=fixes, outdated=record.texts_hash != texts_hash(script))


def _rewrite_view(run_dir: Path, script: dict[str, Any], settings: Settings) -> Rewrite | None:
    proposal = Rewrite.load(run_dir / REWRITE)
    if proposal is None:
        return None
    scenes = script.get("scenes") or []
    stale = {s.group for s in proposal.scenes if s.index >= len(scenes) or scenes[s.index].get("text") != s.before}
    proposal.scenes = [s for s in proposal.scenes if s.group not in stale]
    for scene in proposal.scenes:
        try:
            group = proposal.group_of(scene.index)
            impact = voice_impact(run_dir, settings, script, apply_rewrite(script, group))
        except Exception:  # the page must open whatever the files look like
            continue
        if impact:
            scene.voice_note, scene.voice_silent = impact.message, impact.silent
    return proposal


def _review_view(run_dir: Path, script: dict[str, Any]) -> ReviewView | None:
    """``review.json`` as the page shows it; never raises (the page must open whatever the files look like)."""
    from ..engines.script.script_review import KIND_LABELS, ReviewRecord, texts_hash

    record = ReviewRecord.load(run_dir / rs.REVIEW)
    if record is None:
        return None
    facts = [str(e.get("fact", "")) for e in script.get("essentials") or [] if isinstance(e, dict)]
    try:
        outdated = record.texts_hash != texts_hash(script)
    except Exception:
        outdated = True
    return ReviewView(
        summary=record.review.summary,
        issues=[
            ReviewIssueView(
                scene=i.scene,
                kind=i.kind,
                kind_label=KIND_LABELS.get(i.kind, i.kind),
                explanation=i.explanation,
                suggestion=i.suggestion,
            )
            for i in record.review.issues
        ],
        missed=[facts[i] for i in record.review.missed_essentials if i < len(facts)],
        clear=record.review.clear,
        rewritten=record.rewritten,
        outdated=outdated,
    )


def build_detail(run_dir: Path, settings: Settings, running: str | None = None) -> RunDetail:
    problems: list[str] = []
    own_duration = rs.settings_of_run(run_dir, settings).project.target_duration_seconds
    settings = rs.settings_of_run(run_dir, settings)
    detail = RunDetail(
        id=run_dir.name,
        locked=is_locked(run_dir),
        cost_usd=run_total(run_dir),
        version=run_version(run_dir),
        target_duration=list(own_duration),
        max_scene_words=settings.project.max_scene_words,
        max_hook_words=settings.project.max_hook_words,
        voice=media(run_dir, run_dir / rs.VOICE),
        final=media(run_dir, run_dir / rs.FINAL),
    )
    try:
        detail.stages = stage_states(run_dir, settings, running)
        for view in detail.stages:
            view.label = screen_label(view.stage)
            view.stale_reason = for_screen(view.stale_reason) if view.stale_reason else None
    except Exception as e:  # a hand-broken script.json must not stop the page from opening
        problems.append(f"états des étapes indisponibles : {e}")
    try:
        state = rs.RunState.load(run_dir)
        detail.topic, detail.created_at = state.topic, state.created_at
        detail.brief = state.brief
        detail.angle, detail.context = state.angle, state.context
        detail.own_duration = state.target_duration is not None
        detail.steps = {name: StepSummary(**record.model_dump()) for name, record in state.steps.items()}
        detail.published = [PublicationSummary(**p.model_dump()) for p in state.published.values()]
    except (OSError, ValueError) as e:
        problems.append(f"manifest.json illisible : {e}")

    detail.layers_review = layers_review(run_dir, settings)
    script = _json(run_dir / rs.SCRIPT, problems)
    if not isinstance(script, dict):
        script = {}
        detail.missing.append("Pas encore de script")
    if script:
        try:
            detail.script_check = check_script(script, settings)
        except Exception as e:  # the page must open whatever the script looks like
            problems.append(f"vérification du script impossible : {e}")
    detail.fit = _fit_view(script.get("fit"))
    detail.essentials = [
        EssentialView(fact=str(e.get("fact", "")), scenes=[i for i in e.get("scenes", []) if isinstance(i, int)])
        for e in script.get("essentials") or []
        if isinstance(e, dict)
    ]
    if script:
        detail.review = _review_view(run_dir, script)
        detail.proofreading = _proofreading_view(run_dir, script)
        detail.rewrite = _rewrite_view(run_dir, script, settings)
    detail.title = script.get("title") or None
    detail.description = script.get("description") or None
    detail.hashtags = normalize_hashtags([str(tag) for tag in script.get("hashtags") or []])
    detail.setting = script.get("setting") or None
    detail.palette = script.get("palette") or None
    detail.emotion = script.get("emotion") or None
    if script:
        detail.structure = structure(run_dir, script, settings.project.scene_count[0])

    timeline = _json(run_dir / rs.TIMELINE, problems) or {}
    timings = {int(s.get("index", i)): s for i, s in enumerate(timeline.get("scenes") or []) if isinstance(s, dict)}
    if timings:
        detail.voice_engine = timeline.get("voice_engine")
        detail.duration = round(sum(float(s.get("duration") or 0) for s in timings.values()), 2)
        try:
            detail.reading_warnings = [
                issue.message for issue in reading_speed(Timeline.model_validate(timeline), settings.captions)
            ]
        except Exception as e:  # a hand-broken timeline must not stop the page from opening
            problems.append(f"vitesse de lecture non calculée : {e}")
    else:
        detail.missing.append("Pas encore de voix (timeline.json)")
    if detail.voice is None and timings:
        detail.missing.append("voice.mp3 absent")

    visuals_dir = run_dir / rs.VISUALS_DIR
    index = _json(visuals_dir / VISUALS_INDEX, problems) or {}
    clips_data = _json(run_dir / rs.CLIPS_DIR / "index.json", problems) or {}
    clips_index = clips_data.get("scenes") or {}
    clips_selection = clips_data.get("selected")
    archives = records.active(run_dir)
    detail.archive_enabled = settings.archive.enabled

    for member in script.get("cast") or []:
        if not isinstance(member, dict) or not member.get("id"):
            continue
        entry = (index.get("cast") or {}).get(member["id"]) or {}
        image = _find(visuals_dir / CAST_DIR, str(member["id"]), IMAGE_SUFFIXES)
        detail.cast.append(
            CastView(
                id=str(member["id"]),
                name=str(member.get("name") or ""),
                real_person=bool(member.get("real_person")),
                look=str(member.get("look") or ""),
                image=media(run_dir, image),
                image_kind=_kind(image, entry),
                versions=_versions(run_dir, visuals_dir, visuals_dir / CAST_DIR / str(member["id"])),
                prompt=entry.get("prompt") or None,
            )
        )

    try:
        part_states = scene_states(run_dir, settings, running)
    except Exception as e:  # the page must open whatever the files look like
        problems.append(f"états des scènes indisponibles : {e}")
        part_states = []
    scene_costs = costs_by_scene(run_dir)
    scripted = _scripted(script)
    previews = PreviewState(settings, run_dir)  # the common files are read once for the page
    for i, raw in enumerate(script.get("scenes") or []):
        if not isinstance(raw, dict):
            continue
        model_scene = scripted.scenes[i] if scripted is not None and i < len(scripted.scenes) else None
        entry = (index.get("scenes") or {}).get(str(i)) or {}
        image = scene_image(visuals_dir, i)
        timing = timings.get(i) or {}
        shot = raw.get("shot")
        scene = SceneView(
            index=i,
            text=str(raw.get("text") or ""),
            beat=raw.get("beat"),
            shot=_shot_view(shot) if isinstance(shot, dict) else None,
            claims=[str(c) for c in raw.get("claims") or []],
            emphasis=raw.get("emphasis") or None,
            image=media(run_dir, image),
            image_kind=_kind(image, entry),
            versions=_versions(run_dir, visuals_dir, visuals_dir / f"scene_{i:02d}"),
            prompt=entry.get("prompt") or None,
            image_prompt=raw.get("image_prompt") or None,
            motion_prompt=raw.get("motion_prompt") or None,
            image_prompt_default=(
                generated_keyframe_prompt(settings.visuals.style, scripted, model_scene)
                if scripted is not None and model_scene is not None
                else None
            ),
            motion_prompt_default=(
                generated_motion_prompt(scripted, model_scene, settings.clips.motion_style)
                if scripted is not None and model_scene is not None
                else None
            ),
            start=timing.get("start"),
            duration=timing.get("duration"),
            words=[Word(**w) for w in timing.get("words") or [] if isinstance(w, dict)],
        )
        scene.archive = archives.get(i)
        scene.selected = scene.archive is None and (clips_selection is None or i in clips_selection)
        clip_entry = clips_index.get(str(i)) or {}
        clip_file = _find(run_dir / rs.CLIPS_DIR, f"scene_{i:02d}", _CLIP_SUFFIXES)
        status = clip_entry.get("status") or ("manual" if clip_file else "missing")
        if status == "done" and clip_file is None:
            status = "missing"
        scene.clip = ClipView(
            media=media(run_dir, clip_file) if status != "pending" else None,
            status=status,
            duration=clip_entry.get("duration") or None,
            requested=clip_entry.get("requested") or None,
            task_id=clip_entry.get("task_id") or None,
            provider=clip_entry.get("provider") if clip_entry.get("task_id") else None,
            model=clip_entry.get("model") or ("magi-2" if clip_entry and clip_file else None),
        )
        if i == 0 and clip_file is not None and status != "pending" and settings.clips.hook_min_motion > 0:
            scene.clip.warning = hook_motion_warning(clip_file, settings.clips.hook_min_motion)
        if i < len(part_states):
            scene.states = part_states[i]
            scene.next_after = next_scene_to_validate(part_states, i)
        scene.clip_model_choice = (clips_data.get("scene_models") or {}).get(str(i))
        scene.clip_duration_choice = (clips_data.get("scene_durations") or {}).get(str(i))
        scene.preview = media(run_dir, run_dir / "segments" / f"preview_{i:02d}.mp4")
        scene.preview_stale = previews.stale(i)
        scene.render_notes = previews.notes(i)
        scene.animation_shown = _animation_shown(run_dir, i, raw, scene)
        if i in scene_costs:
            scene.cost_by_step = scene_costs[i]
            scene.cost_usd = round(sum(scene_costs[i].values()), 4)
        detail.scenes.append(scene)
    if script and any(scene.shot is None for scene in detail.scenes):
        problems.append("script.json date d'avant le format dessin animé (pas de plan par scène)")
    missing_images = [s.index for s in detail.scenes if s.image is None]
    if detail.scenes and missing_images:
        detail.missing.append(f"Images manquantes : scènes {', '.join(map(str, missing_images))}")
    if detail.scenes and settings.clips.enabled:
        without = [s.index for s in detail.scenes if s.selected and s.clip.status in ("missing", "pending")]
        if without:
            detail.missing.append(f"Clips pas encore faits : {len(without)} scène(s)")
    if detail.final is None:
        detail.missing.append("Vidéo finale pas encore assemblée")
    elif script:
        detail.caption = _caption(run_dir, script)

    report = _json(run_dir / rs.FACTCHECK, problems)
    if isinstance(report, dict) and isinstance(report.get("checks"), list):
        from ..engines.factcheck.fact_checker import FactCheckReport, changed_scenes, script_hash

        sources = [s for s in report.get("sources") or [] if isinstance(s, dict)]
        checks = []
        for check in report["checks"]:
            numbers = check.get("source_numbers") or []
            picked = [sources[n - 1] for n in numbers if isinstance(n, int) and 0 < n <= len(sources)]
            verdict = str(check.get("verdict") or "unverified")
            checks.append(
                ClaimView(
                    scene=int(check.get("scene") or 0),
                    claim=str(check.get("claim") or ""),
                    verdict=verdict,
                    verdict_label=VERDICT_LABELS.get(verdict, verdict),
                    explanation=str(check.get("explanation") or ""),
                    correction=str(check.get("correction") or ""),
                    sources=[
                        SourceView(title=s.get("title") or s.get("url", ""), url=s.get("url", "")) for s in picked
                    ],
                )
            )
        try:
            outdated = bool(script) and report.get("script_hash") != script_hash(script)
        except Exception:
            outdated = False
        changed: list[int] = []
        try:
            if outdated:
                changed = changed_scenes(script, FactCheckReport.model_validate(report))
        except Exception:
            changed = []
        recheck_usd: float | None = None
        if changed:
            try:
                from ..workflow.planning import plan_stage

                recheck_usd = plan_stage(run_dir, settings, "factcheck").usd_high
            except Exception:
                recheck_usd = None
        detail.factcheck = FactcheckView(
            checks=checks,
            accepted_by_user=bool(report.get("accepted_by_user")),
            outdated=outdated,
            false_count=sum(c.verdict == "false" for c in checks),
            doubtful_count=sum(c.verdict == "doubtful" for c in checks),
            editable_scenes=sorted({c.scene for c in checks if c.verdict != "confirmed"}),
            changed_scenes=changed,
            recheck_usd=recheck_usd,
        )

    detail.assembly_outdated = _assembly_outdated(run_dir, settings, detail)
    try:
        detail.quality = _quality(run_dir, settings, detail, script, timeline)
    except Exception as e:  # the panel must never stop the page from opening
        problems.append(f"panneau Qualité non calculé : {e}")
    detail.problems = problems
    return detail


def _reading_issues(timeline: dict[str, Any], settings: Settings) -> list[Any]:
    """Caption groups read too fast, with their scene (the list ``reading_warnings`` only keeps the sentences)."""
    try:
        return (
            list(reading_speed(Timeline.model_validate(timeline), settings.captions)) if timeline.get("scenes") else []
        )
    except ValueError:
        return []


def _quality(
    run_dir: Path, settings: Settings, detail: RunDetail, raw: dict[str, Any], timeline: dict[str, Any]
) -> list[QualityWarningView]:
    """The « Qualité » panel (#120): what the existing checks say, nothing new, nothing blocking."""
    from ..core.assembly_options import AssemblyOptions
    from ..engines.montage.effects import build_effects
    from ..engines.sound.music import resolve_music

    try:
        script: Script | None = load_script(raw) if raw else None
    except ValueError:
        script = None
    effect_warnings: list[str] = []
    music_warning: str | None = None
    if timeline.get("scenes"):
        options = AssemblyOptions.load(run_dir)
        music_warning = resolve_music(settings, options.music).warning
        scenes = [s for s in raw.get("scenes") or [] if isinstance(s, dict)]
        effect_warnings = build_effects(settings, Timeline.model_validate(timeline), scenes, options).warnings
    hook = detail.scenes[0].clip.warning if detail.scenes else None
    try:
        voice_timeline = Timeline.model_validate(timeline) if timeline.get("scenes") else None
    except ValueError:
        voice_timeline = None
    found: list[QualityWarning] = collect(
        settings,
        script,
        detail.review.issues if detail.review else [],
        _reading_issues(timeline, settings),
        hook,
        effect_warnings,
        music_warning,
        review_outdated=bool(detail.review and detail.review.outdated),
        timeline=voice_timeline,
        sound_warnings=short_sounds(run_dir),
    )
    fallback = detail.voice_engine if detail.voice_engine and detail.voice_engine != "elevenlabs" else None
    spare = (
        [
            QualityWarningView(
                stage="voice",
                rule="",
                message=f"Voix de secours {fallback} : ElevenLabs n'a pas été utilisé.",
                url="",
            )
        ]
        if fallback
        else []
    )
    still = [
        QualityWarningView(stage="keyframes", rule="", message=note, scene=scene.index, url="")
        for scene in detail.scenes
        for note in scene.render_notes
    ]
    return (
        _blocking(detail)
        + spare
        + still
        + [
            QualityWarningView(stage=w.stage, rule=w.rule, message=w.message, scene=w.scene, level=w.level)
            for w in found
        ]
    )


def _assembly_outdated(run_dir: Path, settings: Settings, detail: RunDetail) -> bool:
    """True when the edit choices are no longer those the final video was assembled with (#230)."""
    from ..core.run_state import RunState
    from ..workflow.validation import edit_fingerprint

    if detail.final is None:
        return False
    try:
        recorded = RunState.load(run_dir).edit_fingerprint
        return bool(recorded) and recorded != edit_fingerprint(run_dir, settings)
    except Exception:  # a hint must never stop the page from opening
        return False


#: Step of ``manifest.json`` → stage of the stepper it belongs to, and the name given in the message.
_STEP_STAGE: dict[str, tuple[str, str]] = {
    "script": ("script", "Script"),
    "factcheck": ("factcheck", "Vérification"),
    "voice": ("voice", "Voix"),
    "visuals": ("keyframes", "Images"),
    "captions": ("assemble", "Sous-titres"),
    "clips": ("clips", "Clips"),
    "assemble": ("assemble", "Assemblage"),
}


def _blocking(detail: RunDetail) -> list[QualityWarningView]:
    """What stops the video (#228): a step that failed, a claim judged false and kept as is by nobody.

    These are listed with the others so that the page counts them, but the stage keeps showing them with the button
    that fixes them: a blocking item is never visible only in the list.
    """
    found: list[QualityWarningView] = []
    for name, step in (detail.steps or {}).items():
        if step.error and name in _STEP_STAGE:
            stage, label = _STEP_STAGE[name]
            found.append(
                QualityWarningView(stage=stage, rule="", message=f"{label} : {step.error}", level="blocking", url="")
            )
    check = detail.factcheck
    if check is not None and check.false_count and not check.accepted_by_user:
        n = check.false_count
        text = "1 affirmation jugée fausse." if n == 1 else f"{n} affirmations jugées fausses."
        found.append(QualityWarningView(stage="factcheck", rule="", message=text, level="blocking", url=""))
    return found


def _kind(image: Path | None, entry: dict[str, Any]) -> str:
    """generated / manual / missing. An image that is not the one recorded in the index was dropped by hand."""
    if image is None:
        return "missing"
    if not entry or entry.get("kind") == MANUAL:
        return "manual"
    recorded = entry.get("sha256")
    if recorded and recorded != sha256_file(image):
        return "manual"
    return "generated"


async def watch_run(run_dir: Path, stop: asyncio.Event, heartbeat: float = 15.0) -> AsyncIterator[str]:
    """Server-sent events: ``changed`` when a file of the run changes, a comment line as heartbeat."""
    from watchfiles import awatch

    last = run_version(run_dir)
    yield "event: ready\ndata: " + last + "\n\n"
    async for _ in awatch(run_dir, stop_event=stop, yield_on_timeout=True, rust_timeout=int(heartbeat * 1000)):
        current = run_version(run_dir)
        if current != last:
            last = current
            yield "event: changed\ndata: " + current + "\n\n"
        else:
            yield ": keep-alive\n\n"
