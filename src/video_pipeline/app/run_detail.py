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
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core import costs
from ..core import run_state as rs
from ..core.assembly_options import AssemblyOptions
from ..core.clip_index import INDEX as CLIPS_INDEX
from ..core.config import Settings, round_duration
from ..core.delivery import DELIVERIES, NEUTRAL, NEUTRAL_LABEL, known
from ..core.diagram_plan import DIAGRAM_DIR, PLAN, SIGHTINGS
from ..core.drawings import INDEX as LAYERS_INDEX
from ..core.drawings import LAYERS_DIR, LayerEntry
from ..core.french_texts import french_of
from ..core.run_files import CREDITS, load_script
from ..core.run_lock import is_locked
from ..core.scene2d_choices import CHOICES as LAYERS_CHOICES
from ..core.scene2d_choices import choice_of
from ..core.scene_picture import shown_image
from ..core.script_models import Script
from ..core.segments import INDEX as SEGMENTS_INDEX
from ..core.segments import SEGMENTS_DIR
from ..core.timeline import Timeline
from ..engines.clips.clip_motion import hook_motion_warning
from ..engines.factcheck.fact_checker import VERDICT_LABELS, FactCheckReport, changed_scenes, script_hash
from ..engines.hook.choice import HOOK_CHOICE, read_choice
from ..engines.hook.hook_engine import HISTORY as HOOK_HISTORY
from ..engines.hook.models import HookResult
from ..engines.images.archive import records
from ..engines.images.archive.records import Record as ArchiveRecord
from ..engines.images.image_texts import PROPOSALS, TRANSLATIONS
from ..engines.images.layers.scene_files import scene_versions
from ..engines.images.origin import drawings_of, image_source
from ..engines.images.shot_review import REVIEW_FILE as SHOT_REVIEW
from ..engines.images.visuals import CAST_DIR, history
from ..engines.images.visuals import INDEX as VISUALS_INDEX
from ..engines.images.visuals.prompts import generated_keyframe_prompt, generated_motion_prompt
from ..engines.montage.captions import reading_speed
from ..engines.montage.key_words import key_words
from ..engines.montage.preview_state import PREVIEWS, PreviewState
from ..engines.motion2d.scene2d_effects import SEEN as LAYERS_EFFECTS
from ..engines.publishing.base import PostContent, normalize_hashtags
from ..engines.publishing.cover import COVER_CHOICE
from ..engines.script.proofreader import PROOFREADING, ProofreadingRecord, refusal, texts_hash
from ..engines.script.scene_structure import structure
from ..engines.script.script_review import KIND_LABELS, ReviewRecord
from ..engines.script.script_review import texts_hash as reviewed_texts_hash
from ..engines.script.script_rewrite import REWRITE, Rewrite, apply_rewrite
from ..engines.sound.ambience import short_sounds
from ..engines.sound.music import resolve_music
from ..engines.titles.title_engine import TITLES_FILE
from ..engines.voice.silent_edits import silent_equivalent
from ..engines.voice.voice_generator import expressive_model
from ..workflow import assembled, diagram_choice
from ..workflow.auto_state import AUTO_FILE
from ..workflow.editing import check_script
from ..workflow.hook_choice import HOOK_BEFORE
from ..workflow.legacy_edit import assembled_with_diagram
from ..workflow.planning import plan_stage
from ..workflow.quality import QualityWarning, collect
from ..workflow.readiness import readiness
from ..workflow.scene_actions import next_scene_to_validate
from ..workflow.scene_validation import ScenePartState, costs_by_scene, scene_states
from ..workflow.silent_voice import voice_impact
from ..workflow.validation import for_screen, screen_label, stage_states
from .auto_view import auto_view, finish_label
from .costs_report import run_total
from .layers_review import layers_review
from .plan_view import plan_view
from .run_views import (
    ArchiveUse,
    CastView,
    ClaimView,
    ClipView,
    DeliveryChoice,
    EssentialView,
    FactcheckView,
    FitView,
    FixView,
    ImageVersion,
    Media,
    ProofreadingView,
    QualityWarningView,
    ReviewIssueView,
    ReviewView,
    RunDetail,
    SceneView,
    ShotView,
    SourceView,
    Word,
)
from .runs import PublicationSummary, StepSummary

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
_CLIP_SUFFIXES = (".mp4", ".mov", ".webm")


def _shot_view(run_dir: Path, shot: dict[str, Any]) -> ShotView:
    """The shot of a scene as the page shows it; an ``action`` from before the split is its frame."""
    frame = str(shot.get("frame") or shot.get("action") or "")
    return ShotView(
        frame=frame,
        motion=str(shot.get("motion") or ""),
        camera=str(shot.get("camera") or ""),
        light=str(shot.get("light") or ""),
        characters=[str(c) for c in shot.get("characters") or []],
        frame_fr=french_of(run_dir, frame),
        motion_fr=french_of(run_dir, str(shot.get("motion") or "")),
    )


def _versions(run_dir: Path, visuals_dir: Path, found: list[history.Version]) -> list[ImageVersion]:
    """The versions of an image as the page shows them (empty for a run made before the history)."""
    out: list[ImageVersion] = []
    for v in found:
        shown = media(run_dir, visuals_dir / v.file)
        if shown is not None:
            out.append(ImageVersion(id=v.id, image=shown, kind=v.kind, date=v.date, prompt=v.prompt or None))
    return out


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


#: Every file of a run that a screen shows and a task or a choice writes. A panel reads the API again only when
#: :func:`run_version` changes: a file missing here leaves its old content on screen (#464). This fingerprint only
#: refreshes the page: it enters no cache key and no stage fingerprint.
WATCHED = (
    rs.MANIFEST,
    AUTO_FILE,
    costs.COSTS,
    rs.SCRIPT,
    rs.FACTCHECK,
    rs.TIMELINE,
    rs.AMBIENCE,
    rs.ASSEMBLY,
    rs.REVIEW,
    f"{DIAGRAM_DIR}/{PLAN}",
    f"{DIAGRAM_DIR}/{SIGHTINGS}",
    rs.FINAL,
    rs.VOICE,
    rs.HOOK,
    HOOK_CHOICE,
    HOOK_HISTORY,
    HOOK_BEFORE,
    PROPOSALS,
    PROOFREADING,
    REWRITE,
    SHOT_REVIEW,
    TITLES_FILE,
    COVER_CHOICE,
    f"{rs.VISUALS_DIR}/{VISUALS_INDEX}",
    f"{rs.VISUALS_DIR}/{TRANSLATIONS}",
    f"{rs.VISUALS_DIR}/{history.HISTORY}",
    f"{rs.VISUALS_DIR}/{records.RECORDS}",
    f"{rs.VISUALS_DIR}/{LAYERS_DIR}/{LAYERS_INDEX}",
    f"{rs.VISUALS_DIR}/{LAYERS_DIR}/{LAYERS_CHOICES}",
    f"{rs.VISUALS_DIR}/{LAYERS_DIR}/{LAYERS_EFFECTS}",
    f"{rs.CLIPS_DIR}/{CLIPS_INDEX}",
    f"{SEGMENTS_DIR}/{SEGMENTS_INDEX}",
    f"{SEGMENTS_DIR}/{PREVIEWS}",
)


def run_version(run_dir: Path) -> str:
    """Fingerprint of the files a screen shows (sha256 of their sizes and dates)."""
    digest = hashlib.sha256()
    for name in WATCHED:
        path = run_dir / name
        if path.exists():
            stat = path.stat()
            digest.update(f"{name}:{stat.st_mtime_ns}:{stat.st_size};".encode())
    return digest.hexdigest()[:16]


def _find(folder: Path, stem: str, suffixes: tuple[str, ...]) -> Path | None:
    return next((folder / f"{stem}{s}" for s in suffixes if (folder / f"{stem}{s}").is_file()), None)


def _caption(run_dir: Path, script: dict[str, Any]) -> str:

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
    record = ReviewRecord.load(run_dir / rs.REVIEW)
    if record is None:
        return None
    facts = [str(e.get("fact", "")) for e in script.get("essentials") or [] if isinstance(e, dict)]
    try:
        outdated = record.texts_hash != reviewed_texts_hash(script)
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


def _clip_view(run_dir: Path, settings: Settings, i: int, clips_index: dict[str, Any]) -> ClipView:
    """The clip of scene ``i``: what was asked for and what is on disk."""
    clip_entry = clips_index.get(str(i)) or {}
    clip_file = _find(run_dir / rs.CLIPS_DIR, f"scene_{i:02d}", _CLIP_SUFFIXES)
    status = clip_entry.get("status") or ("manual" if clip_file else "missing")
    if status == "done" and clip_file is None:
        status = "missing"
    view = ClipView(
        media=media(run_dir, clip_file) if status != "pending" else None,
        status=status,
        duration=clip_entry.get("duration") or None,
        requested=clip_entry.get("requested") or None,
        task_id=clip_entry.get("task_id") or None,
        provider=clip_entry.get("provider") if clip_entry.get("task_id") else None,
        model=clip_entry.get("model") or ("magi-2" if clip_entry and clip_file else None),
    )
    if i == 0 and clip_file is not None and status != "pending" and settings.clips.hook_min_motion > 0:
        view.warning = hook_motion_warning(clip_file, settings.clips.hook_min_motion)
    return view


@dataclass
class _SceneSources:
    """What the cards of the scenes are read from, loaded once for the page."""

    scripted: Script | None
    timings: dict[int, dict[str, Any]]
    index: dict[str, Any]
    clips: dict[str, Any]
    archives: dict[int, ArchiveRecord]
    part_states: list[dict[str, ScenePartState]]
    costs: dict[int, dict[str, float]]
    #: The common files of the previews, read once.
    previews: PreviewState


def _scene_view(run_dir: Path, settings: Settings, i: int, raw: dict[str, Any], sources: _SceneSources) -> SceneView:
    """The card of one scene."""
    scripted, timings, index = sources.scripted, sources.timings, sources.index
    clips_data, archives, part_states = sources.clips, sources.archives, sources.part_states
    scene_costs, previews = sources.costs, sources.previews
    visuals_dir = run_dir / rs.VISUALS_DIR
    clips_index = clips_data.get("scenes") or {}
    clips_selection = clips_data.get("selected")
    model_scene = scripted.scenes[i] if scripted is not None and i < len(scripted.scenes) else None
    entry = (index.get("scenes") or {}).get(str(i)) or {}
    image = shown_image(visuals_dir, i)
    timing = timings.get(i) or {}
    shot = raw.get("shot")
    scene = SceneView(
        index=i,
        text=str(raw.get("text") or ""),
        beat=raw.get("beat"),
        shot=_shot_view(run_dir, shot) if isinstance(shot, dict) else None,
        claims=[str(c) for c in raw.get("claims") or []],
        delivery=known(raw.get("delivery")) or NEUTRAL,
        emphasis=raw.get("emphasis") or None,
        image=media(run_dir, image),
        image_kind=_kind(image, entry, drawings_of(visuals_dir, i), i in archives),
        versions=_versions(run_dir, visuals_dir, scene_versions(visuals_dir, i)),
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
    scene.clip = _clip_view(run_dir, settings, i, clips_index)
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
    return scene


def _scene_views(
    detail: RunDetail,
    run_dir: Path,
    settings: Settings,
    running: str | None,
    script: dict[str, Any],
    timings: dict[int, dict[str, Any]],
    index: dict[str, Any],
    problems: list[str],
) -> None:
    """One card per scene."""
    clips_data = _json(run_dir / rs.CLIPS_DIR / "index.json", problems) or {}
    archives = records.active(run_dir)
    detail.archive_enabled = settings.archive.enabled
    try:
        part_states = scene_states(run_dir, settings, running)
    except Exception as e:  # the page must open whatever the files look like
        problems.append(f"états des scènes indisponibles : {e}")
        part_states = []
    sources = _SceneSources(
        scripted=_scripted(script),
        timings=timings,
        index=index,
        clips=clips_data,
        archives=archives,
        part_states=part_states,
        costs=costs_by_scene(run_dir),
        previews=PreviewState(settings, run_dir),
    )
    for i, raw in enumerate(script.get("scenes") or []):
        if isinstance(raw, dict):
            detail.scenes.append(_scene_view(run_dir, settings, i, raw, sources))
    detail.archive_uses = [ArchiveUse(scene=i, times=records.shown_at(timings.get(i))) for i in sorted(archives)]
    detail.archive_blockers = sorted(archives) if len(archives) >= settings.archive.max_per_video else []


def _manifest_block(detail: RunDetail, run_dir: Path, problems: list[str]) -> None:
    """What ``manifest.json`` says."""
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


def _script_block(
    detail: RunDetail, run_dir: Path, settings: Settings, script: dict[str, Any], problems: list[str]
) -> None:
    """The texts of the script and what was said about them."""
    if script:
        try:
            detail.script_check = check_script(script, settings)
        except Exception as e:  # the page must open whatever the script looks like
            problems.append(f"vérification du script impossible : {e}")
    detail.fit = _fit_view(script.get("fit"))
    detail.plan = plan_view(run_dir, script)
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
    detail.setting_fr = french_of(run_dir, str(detail.setting or ""))
    detail.palette = script.get("palette") or None
    detail.emotion = script.get("emotion") or None
    if script:
        detail.structure = structure(run_dir, script, settings.project.scene_count[0])


def _voice_block(
    detail: RunDetail, run_dir: Path, settings: Settings, problems: list[str]
) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    """The voice: the timeline and the timing of each scene."""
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
    return timeline, timings


def _cast_views(detail: RunDetail, run_dir: Path, script: dict[str, Any], index: dict[str, Any]) -> None:
    """One card per character."""
    visuals_dir = run_dir / rs.VISUALS_DIR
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
                look_fr=french_of(run_dir, str(member.get("look") or "")),
                image=media(run_dir, image),
                image_kind=_kind(image, entry),
                versions=_versions(
                    run_dir, visuals_dir, history.versions(visuals_dir, visuals_dir / CAST_DIR / str(member["id"]))
                ),
                prompt=entry.get("prompt") or None,
            )
        )


def _missing_block(
    detail: RunDetail, run_dir: Path, settings: Settings, script: dict[str, Any], problems: list[str]
) -> None:
    """What is not there yet, and the caption of a finished video."""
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


def _factcheck_block(
    detail: RunDetail, run_dir: Path, settings: Settings, script: dict[str, Any], problems: list[str]
) -> None:
    """The verdicts of the fact-check."""
    report = _json(run_dir / rs.FACTCHECK, problems)
    if isinstance(report, dict) and isinstance(report.get("checks"), list):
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


def build_detail(run_dir: Path, settings: Settings, running: str | None = None) -> RunDetail:
    problems: list[str] = []
    own_duration = rs.settings_of_run(run_dir, settings).project.target_duration_seconds
    settings = rs.settings_of_run(run_dir, settings)
    detail = RunDetail(
        id=run_dir.name,
        locked=is_locked(run_dir),
        cost_usd=run_total(run_dir),
        version=run_version(run_dir),
        hook_to_choose=HookResult.load(run_dir) is not None and read_choice(run_dir) is None,
        target_duration=list(own_duration),
        max_scene_words=settings.project.max_scene_words,
        max_hook_words=settings.project.max_hook_words,
        deliveries=[DeliveryChoice(id=NEUTRAL, label=NEUTRAL_LABEL)]
        + [DeliveryChoice(id=key, label=label) for key, (label, _) in DELIVERIES.items()],
        delivery_supported=settings.use_elevenlabs and expressive_model(settings.voice.elevenlabs_model),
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
    _manifest_block(detail, run_dir, problems)

    detail.layers_review = layers_review(run_dir, settings)
    script = _json(run_dir / rs.SCRIPT, problems)
    if not isinstance(script, dict):
        script = {}
        detail.missing.append("Pas encore de script")
    _script_block(detail, run_dir, settings, script, problems)
    timeline, timings = _voice_block(detail, run_dir, settings, problems)
    index = _json(run_dir / rs.VISUALS_DIR / VISUALS_INDEX, problems) or {}
    _cast_views(detail, run_dir, script, index)
    _scene_views(detail, run_dir, settings, running, script, timings, index, problems)
    _missing_block(detail, run_dir, settings, script, problems)
    _factcheck_block(detail, run_dir, settings, script, problems)
    detail.outdated_scenes, detail.outdated_reason = assembled.why_outdated(run_dir, settings)
    detail.assembly_outdated = detail.outdated_reason is not None
    detail.old_montage = detail.final is not None and not assembled_with_diagram(run_dir)
    detail.readiness = readiness(run_dir, settings)
    try:
        detail.quality = _quality(run_dir, settings, detail, script, timeline)
    except Exception as e:  # the panel must never stop the page from opening
        problems.append(f"panneau Qualité non calculé : {e}")
    detail.problems = problems
    detail.auto = auto_view(run_dir, detail.stages)
    detail.finish_label = finish_label(run_dir)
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
        effect_warnings = key_words(scenes, Timeline.model_validate(timeline))[1]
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
        diagram_reasons=diagram_choice.reasons(run_dir),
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


def _kind(image: Path | None, entry: dict[str, Any], drawn: Iterable[LayerEntry] = (), archived: bool = False) -> str:
    """generated / manual (dropped) / restored / archive / missing (:mod:`..engines.images.origin`)."""
    if image is None:
        return "missing"
    source = image_source(image, entry, drawn, archived)
    return "manual" if source == "dropped" else source


async def watch_run(run_dir: Path, stop: asyncio.Event, heartbeat: float = 15.0) -> AsyncIterator[str]:
    """Server-sent events: ``changed`` when a file of the run changes, a comment line as heartbeat."""
    # Late: a compiled watcher, only for this stream.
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
