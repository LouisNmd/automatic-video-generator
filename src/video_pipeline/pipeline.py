"""Pipeline orchestrator: resumable steps and a human validation pause.

Steps run in order: script → factcheck → voice → visuals (key frames) →
captions, then, after the human check, clips (MAGI-2, paid) and assemble.
Every step can be re-run: it reuses what is still valid (unchanged scene
text, unchanged shot…) and only redoes what changed or what is explicitly
forced. Editing ``script.json`` and running ``resume`` or ``assemble`` is
therefore enough to apply the edit.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from loguru import logger

from . import ambience, costs, events, image_texts, validation
from . import run_state as rs
from .archive import queries as archive_queries
from .assembler import Assembler
from .captions import CaptionsGenerator
from .clip_models import ClipModel, get_model
from .clips import ClipGenerator
from .config import Settings, check_duration, data_root
from .effects import AssemblyOptions, build_effects
from .fact_checker import VERDICT_LABELS, FactChecker, FactCheckReport, script_hash
from .image_rewriter import ImageRewriter
from .llm import LLMClient
from .loudness import music_gain as music_gain_for
from .motion_writer import MotionWriter, apply_motions, write_json_atomic
from .music import MusicChoice, credit_line, resolve_music
from .plan_writer import PlanWriter
from .proofreader import Proofreader
from .review import clips_estimate, validation_checklist
from .run_lock import run_lock
from .run_state import RunState, run_settings
from .scene_render import assemble_from_segments
from .script_generator import Idea, ScriptGenerator
from .script_models import Script, validate_script
from .script_review import ReviewRecord, ScriptReviewer, texts_hash
from .script_rewrite import MAX_INSTRUCTIONS, REWRITE, Rewrite, apply_rewrite, build_proposal
from .timeline import Timeline
from .utils import create_run_directory
from .visuals import KeyframeGenerator, load_script
from .voice_generator import VoiceGenerator, scene_beats

T = TypeVar("T")

#: Steps that can be forced with ``regenerate``.
REGENERABLE = ("script", "factcheck", "voice", "visuals", "captions", "clips")


class FactCheckBlocked(RuntimeError):
    """Raised when the fact-check found false claims and the user has not accepted them."""


_STATE_NAMES = {
    "validated": "validée",
    "to_validate": "à valider",
    "stale": "à revalider",
    "running": "en cours",
    "failed": "en échec",
    "ready": "prête",
    "locked": "verrouillée",
    "skipped": "sans objet",
}


class Pipeline:
    """Orchestrates the semi-automatic video generation pipeline."""

    def __init__(self, settings: Settings, on_event: events.Listener | None = None) -> None:
        """Args:
        settings: the settings to use (the caller loads them; the pipeline never reads a file itself).
        on_event: receives progress events (see :mod:`.events`) during each command; none by default.
        """
        self.settings = settings
        self.on_event = on_event
        self._script_gen: ScriptGenerator | None = None
        self._fact_checker: FactChecker | None = None
        self._motion_writer: MotionWriter | None = None
        self._reviewer: ScriptReviewer | None = None
        self.voice_gen = VoiceGenerator(settings)
        self.visuals = KeyframeGenerator(settings)
        self.clips = ClipGenerator(settings)
        self.captions = CaptionsGenerator(settings)
        self.assembler = Assembler(settings)

    @property
    def script_gen(self) -> ScriptGenerator:
        # Created lazily: commands that do not write a script need no API key.
        if self._script_gen is None:
            self._script_gen = ScriptGenerator(self.settings)
        return self._script_gen

    @property
    def reviewer(self) -> ScriptReviewer:
        if self._reviewer is None:
            self._reviewer = ScriptReviewer(self.settings)
        return self._reviewer

    @property
    def motion_writer(self) -> MotionWriter:
        # Created lazily, like the script writer: the other commands need no API key.
        if self._motion_writer is None:
            self._motion_writer = MotionWriter(self.settings)
        return self._motion_writer

    @property
    def fact_checker(self) -> FactChecker:
        if self._fact_checker is None:
            self._fact_checker = FactChecker(self.settings)
        return self._fact_checker

    # ------------------------------------------------------------------ commands

    def generate_assets(
        self,
        topic: str,
        until: str | None = None,
        brief: str = "",
        duration: tuple[int, int] | None = None,
        title: str = "",
        angle: str = "",
        context: str = "",
        emotion: str = "",
    ) -> Path:
        """Create a run for ``topic``, generate its assets, then pause for validation.

        Args:
            until: stop after this stage (see :data:`validation.UNTIL_STAGES`); None = everything up to the pause.
            duration: duration of this video [min, max] in seconds (20-90), kept in the manifest; None = the
                settings' one.
            brief: angle or context to follow, kept in the manifest and used at every script (re)generation. The
                run folder is named from ``topic`` only.

        Raises:
            ValueError: if ``brief`` is too long or ``duration`` is outside the allowed bounds.
        """
        brief = rs.check_brief(brief)
        angle, context = rs.check_angle(angle, context)
        title = title.strip()[:100]
        if duration is not None:
            duration = check_duration(*duration)
        with events.listening(self.on_event):
            run_dir = create_run_directory(self.settings.output_dir, title or topic)
            with run_lock(run_dir, "generate"):
                RunState(
                    topic=topic,
                    brief=brief,
                    target_duration=duration,
                    title=title,
                    angle=angle,
                    context=context,
                    emotion=emotion,
                ).save(run_dir)
                events.emit("run", run=run_dir.name, path=str(run_dir), topic=topic)
                logger.info(f"Starting asset generation in {run_dir}")
                self.resume(run_dir, until=until)
        return run_dir

    def resume(
        self,
        run_dir: Path,
        force: dict[str, set[int] | None] | None = None,
        accept_factcheck: bool = False,
        clip_model: str | None = None,
        until: str | None = None,
        duration: tuple[int, int] | None = None,
    ) -> Path:
        """Bring every asset of ``run_dir`` up to date, then pause for validation.

        Args:
            force: step name → scene indexes to redo (``None`` = every scene).
            accept_factcheck: go on even if the fact-check found false claims.
            clip_model: animation model for the clips made by this call (the default one when None).
            until: stop right after this validation stage (``script``, ``factcheck``, ``voice``, ``cast``,
                ``keyframes``). Nothing after it is computed nor paid for. The app validates one stage at a time.
            duration: new duration of this video [min, max] (20-90 s), stored in the manifest; only with a script
                that is written again (``force`` has ``script``).
        """
        if until is not None and until not in validation.UNTIL_STAGES:
            raise ValueError(f"--until attend une étape parmi : {', '.join(validation.UNTIL_STAGES)}")
        run_dir = run_dir.resolve()
        if duration is not None:
            duration = check_duration(*duration)
            if "script" not in (force or {}):
                raise ValueError("Une nouvelle durée ne s'applique qu'à un script réécrit (étape script).")
        with events.listening(self.on_event), run_lock(run_dir, "resume"):
            if duration is not None:
                state = RunState.load(run_dir)
                state.target_duration = duration
                state.save(run_dir)
            return self._resume(run_dir, force or {}, accept_factcheck, get_model(self.settings, clip_model), until)

    def _resume(
        self,
        run_dir: Path,
        force: dict[str, set[int] | None],
        accept_factcheck: bool,
        clip_model: ClipModel,
        until: str | None = None,
    ) -> Path:
        timeline, visuals = self._refresh(run_dir, force, accept_factcheck, until)
        if "clips" in force:
            assert timeline is not None  # no until here: the whole refresh ran
            # Clips are paid: they are only made when asked (animate, assemble, regenerate clips).
            # With --scene, only those scenes are generated, even if others have no clip yet, and they
            # join the selection of the run: asking for a clip means it must be used in the video.
            scenes = self._scenes(force, "clips", len(visuals))
            only = None if force["clips"] is None else scenes
            if force["clips"] is not None:
                ClipGenerator.add_to_selection(run_dir / rs.CLIPS_DIR, scenes, len(visuals))
            self._step_clips(run_dir, RunState.load(run_dir), timeline, visuals, scenes, only, clip_model)
            logger.success(f"Clips prêts dans {run_dir / rs.CLIPS_DIR}")
            return run_dir
        if until is not None:
            logger.success(
                f"Étape « {until} » faite. Validez-la dans l'application, ou : video-gen validate {run_dir} {until}"
            )
            return run_dir
        assert timeline is not None
        logger.success("Assets prêts. Validez-les avant l'animation et l'assemblage.")
        self._print_validation_checklist(run_dir, timeline)
        return run_dir

    def animate(
        self,
        run_dir: Path,
        accept_factcheck: bool = False,
        scenes: set[int] | None = None,
        select_all: bool = False,
        clip_model: str | None = None,
    ) -> Path:
        """Apply any pending edit, then make the missing clips of the selected scenes, without assembling.

        Args:
            scenes: the scenes to animate from now on (stored in the run). None keeps the stored selection.
            select_all: animate every scene from now on (clears the selection).
        """
        run_dir = run_dir.resolve()
        model = get_model(self.settings, clip_model)
        with events.listening(self.on_event), run_lock(run_dir, "animate"):
            timeline, visuals = self._full_refresh(run_dir, accept_factcheck)
            if scenes is not None or select_all:
                ClipGenerator.set_selection(run_dir / rs.CLIPS_DIR, scenes, len(visuals))
            self._step_clips(run_dir, RunState.load(run_dir), timeline, visuals, set(), None, model)
        logger.success(f"Clips prêts dans {run_dir / rs.CLIPS_DIR}. Puis : video-gen assemble {run_dir}")
        return run_dir

    def assemble(self, run_dir: Path, accept_factcheck: bool = False, music: str | None = None) -> Path:
        """Apply any pending edit, then assemble the final video.

        ``music`` (CLI ``--music``) is saved as the choice of this video before assembling: a catalogue id,
        ``"mine"`` or ``"none"``.
        """
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "assemble"):
            if music is not None:
                options = AssemblyOptions.load(run_dir)
                options.music = music.strip() or "none"
                options.save(run_dir)
            return self._assemble(run_dir, accept_factcheck)

    def preview(self, run_dir: Path, scene: int) -> Path:
        """Render scene ``scene`` (from 0) alone, with its voice, to ``segments/preview_NN.mp4`` (free)."""
        from .scene_render import render_preview

        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "preview"):
            return render_preview(self.settings, run_dir, scene)

    def layers(
        self,
        run_dir: Path,
        scenes: set[int] | None = None,
        redraw: set[str] | None = None,
        then_preview: bool = False,
    ) -> Path:
        """Draw the layers of the 2D engine (Gemini, paid) and compose the free still image of each scene.

        Only the scenes with a staging are drawn; the others keep their key frame. A drawing already made is never
        paid again; each one is asked once, and one that the check refused is kept and listed for the user (#275).

        With ``then_preview`` the preview of each scene drawn is rendered afterwards in the same task, under the same
        lock (free, #272). A drawing that failed stops the task before it (``generate`` raises), and a scene that
        stays unplayable is skipped with its reason.
        """
        from .layers.generator import LayerGenerator, flagged_lines

        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "layers"):
            raw = self._load_script(run_dir)
            with costs.context(run_dir, "visuals"):
                report = LayerGenerator(self.settings).generate(raw, run_dir / rs.VISUALS_DIR, scenes, redraw)
            for index, why in sorted(report.unplayable.items()):
                logger.warning(f"Scène {index + 1} : {why}")
            for line in flagged_lines(report.flagged):
                print(line)
            if then_preview:
                from .scene_render import render_preview

                for number in sorted(
                    {i for each in report.scenes_of.values() for i in each} if scenes is None else scenes
                ):
                    if number in report.unplayable:
                        continue
                    events.progress("visuals", f"Aperçu de la scène {number + 1}…", phase="preview")
                    render_preview(self.settings, run_dir, number)
        return run_dir

    def _assemble(self, run_dir: Path, accept_factcheck: bool) -> Path:
        timeline, visuals = self._full_refresh(run_dir, accept_factcheck)
        state = RunState.load(run_dir)
        clips = self._step_clips(run_dir, state, timeline, visuals, set())

        if not self.settings.assembler.from_segments:
            from .motion2d.render import two_d_scenes

            drawn = two_d_scenes(run_dir, len(timeline.scenes), {i for i, c in enumerate(clips) if c is not None})
            if drawn:
                numbers = ", ".join(str(i + 1) for i in drawn)
                raise ValueError(
                    f"Les scènes {numbers} sont dessinées par le moteur 2D : elles n'existent qu'en segments. "
                    "Remettez `assembler.from_segments: true` (ou refaites ces scènes avec des images fixes)."
                )

        output = run_dir / rs.FINAL
        options = AssemblyOptions.load(run_dir)
        if options.transition_scenes and not self.settings.assembler.from_segments:
            raise ValueError(
                "Les transitions entre scènes demandent le montage par scènes : remettez "
                "`assembler.from_segments: true`, ou retirez les transitions au Montage."
            )
        music = resolve_music(self.settings, options.music)
        if music.warning:
            logger.warning(f"Musique : {music.warning}")
        self._write_music_credit(run_dir, music)
        ambience.write_credit(run_dir)
        music_gain = 0.0
        if music.personal and music.path is not None:
            # The user's own music is brought to the level of the shipped tracks (a fixed gain, #150).
            music_gain, gain_warning = music_gain_for(music.path)
            if gain_warning:
                logger.warning(f"Musique : {gain_warning}")
        edit = build_effects(self.settings, timeline, self._raw_scenes(run_dir), options)
        for warning in edit.warnings:
            logger.warning(f"Montage : {warning}")
        from .scene_render import undrawn_2d_warning

        undrawn = undrawn_2d_warning(run_dir, len(timeline.scenes), {i for i, c in enumerate(clips) if c is not None})
        if undrawn:
            logger.warning(f"Montage : {undrawn}")
        self._run_step(
            run_dir,
            state,
            "assemble",
            lambda: (
                assemble_from_segments(self.settings, run_dir, output, music.path, music.start, music_gain)
                if self.settings.assembler.from_segments
                else self.assembler.assemble(
                    self._stills(visuals),
                    [scene.duration for scene in timeline.scenes],
                    run_dir / rs.VOICE,
                    run_dir / rs.CAPTIONS,
                    output,
                    music.path,
                    clips,
                    edit,
                    music.start,
                    music_gain,
                    ambience.backgrounds(run_dir, timeline),
                )
            ),
            lambda _: f"{timeline.duration:.1f}s",
        )
        self._record_assembly(run_dir)
        logger.success(f"Vidéo finale prête : {output}")
        return output

    def _record_assembly(self, run_dir: Path) -> None:
        """Write what the video was assembled with in the manifest; never fails the assembly."""
        from . import __version__
        from .validation import edit_fingerprint

        try:
            state = RunState.load(run_dir)
            state.app_version = __version__
            state.edit_fingerprint = edit_fingerprint(run_dir, self.settings)
            state.save(run_dir)
        except Exception as e:  # must not cost a finished video
            logger.warning(f"Informations du montage non enregistrées : {e}")

    def _write_music_credit(self, run_dir: Path, music: MusicChoice) -> None:
        """Keep the optional « Musique : … » line of ``credits.txt`` in step with the chosen track."""
        path = run_dir / "credits.txt"
        lines = [
            x
            for x in (path.read_text(encoding="utf-8").splitlines() if path.exists() else [])
            if not x.startswith("Musique : ")
        ]
        line = credit_line(music) if self.settings.assembler.music_credit else None
        if line:
            lines.append(line)
        if lines or path.exists():
            path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    @staticmethod
    def _stills(visuals: list[Path | None]) -> list[Path]:
        """The images of the classic assembly: a scene without key frame (2D engine, #271) cannot be shown by it."""
        missing = [str(i + 1) for i, frame in enumerate(visuals) if frame is None]
        if missing:
            raise ValueError(
                f"Scènes {', '.join(missing)} : pas d'image clé, et le montage classique en a besoin. "
                "Activez assembler.from_segments (moteur 2D) ou dessinez l'image clé de ces scènes."
            )
        return [frame for frame in visuals if frame is not None]

    def _full_refresh(self, run_dir: Path, accept_factcheck: bool) -> tuple[Timeline, list[Path | None]]:
        timeline, visuals = self._refresh(run_dir, {}, accept_factcheck)
        assert timeline is not None
        return timeline, visuals

    def _refresh(
        self,
        run_dir: Path,
        force: dict[str, set[int] | None],
        accept_factcheck: bool = False,
        until: str | None = None,
    ) -> tuple[Timeline | None, list[Path | None]]:
        """Run every asset step; each one only redoes what changed or is forced.

        With ``until``, the steps after that stage are not run at all (their timeline or images are None or empty).
        """
        state = RunState.load(run_dir)
        script = self._step_script(run_dir, state, "script" in force)
        if until == "script":
            return None, []
        self._step_factcheck(run_dir, state, script, "factcheck" in force, accept_factcheck)
        if until == "factcheck":
            return None, []
        texts = [scene["text"] for scene in script["scenes"]]
        timeline = self._step_voice(
            run_dir, state, texts, self._scenes(force, "voice", len(texts)), scene_beats(script["scenes"])
        )
        if until == "voice":
            self._step_captions(run_dir, state, timeline)
            return timeline, []
        if until == "cast":
            self._step_visuals(run_dir, state, script, set(), cast_only=True)
            self._step_captions(run_dir, state, timeline)
            return timeline, []
        visuals = self._step_visuals(run_dir, state, script, self._scenes(force, "visuals", len(texts)))
        self._step_captions(run_dir, state, timeline)
        return timeline, visuals

    def write_motion(
        self,
        run_dir: Path,
        scenes: set[int] | None = None,
        force: bool = False,
        hint: str | None = None,
        propose: bool = False,
    ) -> Path | dict[str, Any]:
        """Write the motion of the scenes that have none (``force``: rewrite the asked ones too).

        Only Claude is called: no image and no clip is made or paid for here. The clips of the changed scenes
        are made again at the next animation, which asks for them. ``motion`` is not a step of the manifest:
        ``resume`` never writes it.

        Args:
            scenes: scene indexes to write (``None`` = every scene).
            force: also rewrite a motion the user wrote or that was written before.
            hint: a free instruction for Claude, for the asked scenes.
            propose: return ``{"motions": {scene: text}}`` and save nothing: the app shows the proposal and the
                person saves it with the texts. The asked scenes are rewritten even when they have a motion.
        """
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "motion"):
            return self._write_motion(run_dir, scenes, force or propose, hint, propose)

    def _write_motion(
        self, run_dir: Path, scenes: set[int] | None, force: bool, hint: str | None, propose: bool
    ) -> Path | dict[str, Any]:
        raw = self._load_script(run_dir)
        script: Script = load_script(raw)
        count = len(script.scenes)
        asked = set(range(count)) if scenes is None else set(scenes)
        outside = sorted(i for i in asked if not 0 <= i < count)
        if outside:
            raise ValueError(f"Scènes inconnues : {', '.join(map(str, outside))} (le script en a {count})")
        targets = sorted(i for i in asked if force or not script.scenes[i].shot.motion.strip())
        events.step("motion", "started")
        if not targets:
            logger.info("Toutes les scènes demandées ont déjà un mouvement : rien à écrire (--force pour les refaire).")
            events.step("motion", "done", detail="rien à écrire")
            return {"motions": {}} if propose else run_dir
        try:
            logger.info(f"Mouvement à écrire (Claude) pour les scènes {', '.join(map(str, targets))}")
            with costs.context(run_dir, "motion"):
                motions = self.motion_writer.write(script, targets, hint)
            if propose:
                events.step("motion", "done", detail=f"{len(motions)} proposition(s)")
                return {"motions": {str(i): text for i, text in motions.items()}}
            original = run_dir / rs.SCRIPT_ORIGINAL
            if not original.exists():
                # Kept once, like the first edit of the app: the script as it was generated.
                original.write_text((run_dir / rs.SCRIPT).read_text(encoding="utf-8"), encoding="utf-8")
            write_json_atomic(run_dir / rs.SCRIPT, apply_motions(raw, motions))
        except Exception as e:
            events.step("motion", "failed", error=str(e))
            raise
        events.step("motion", "done", detail=f"{len(motions)} scène(s)")
        logger.success(f"Mouvement écrit pour {len(motions)} scène(s) dans {run_dir / rs.SCRIPT}")
        logger.info(
            "Rien n'a été payé pour les images ni les clips. Les clips de ces scènes seront refaits "
            "à la prochaine animation, sur demande explicite."
        )
        return run_dir

    def propose_plan(self, run_dir: Path, index: int) -> dict[str, Any]:
        """Propose the shot and staging of one scene (#300). Nothing is saved: the person accepts it."""
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "plan"):
            script = load_script(self._load_script(run_dir))
            if not 0 <= index < len(script.scenes):
                raise ValueError(f"Scène {index + 1} inconnue")
            if not script.scenes[index].text.strip():
                raise ValueError(f"Écrivez d'abord le texte de la scène {index + 1}, puis enregistrez.")
            events.step("motion", "started")
            try:
                with costs.context(run_dir, "script"):
                    plan = PlanWriter(self.settings).write(script, index)
            except Exception as e:
                events.step("motion", "failed", error=str(e))
                raise
            events.step("motion", "done", detail="1 proposition")
            return {"scene": index, **plan.model_dump(mode="json", exclude_none=True)}

    def image_text(
        self, run_dir: Path, index: int, hint: str | None = None, french: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """The texts of one scene's drawing (#391): rewritten (``hint``), from French (``french``), else translated.

        A rewrite or an edited French text is stored as a proposal; nothing is applied to the script.
        """
        run_dir = run_dir.resolve()
        settings = rs.settings_of_run(run_dir, self.settings)
        with events.listening(self.on_event), run_lock(run_dir, "image-text"):
            script = load_script(self._load_script(run_dir))
            if not 0 <= index < len(script.scenes):
                raise ValueError(f"Scène {index + 1} inconnue")
            plan = image_texts.drawing(settings, run_dir / rs.VISUALS_DIR, script, index)
            writer = ImageRewriter(settings)
            events.step("motion", "started")
            try:
                with costs.context(run_dir, "script"):
                    proposal = None
                    if hint is not None:
                        proposal = writer.rewrite(run_dir, script, index, plan, hint)
                    elif french:
                        proposal = writer.from_french(run_dir, plan, french)
                    else:
                        writer.to_french(run_dir, plan)
            except Exception as e:
                events.step("motion", "failed", error=str(e))
                raise
            if proposal is not None:
                image_texts.save_proposal(run_dir, index, proposal)
            events.step("motion", "done", detail="1 proposition" if proposal else "traduction")
            return {"scene": index, "proposal": proposal.model_dump() if proposal else None}

    def archive_queries(self, run_dir: Path, scene: int) -> dict[str, Any]:
        """Search words for an archive picture of ``scene`` (#305). Nothing is searched nor saved."""
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "archive"):
            script = load_script(self._load_script(run_dir))
            if not 0 <= scene < len(script.scenes):
                raise ValueError(f"Scène {scene + 1} inconnue")
            with costs.context(run_dir, "visuals"), costs.scene(scene):
                queries = archive_queries.propose(self.settings, script, scene)
            return {"scene": scene, "queries": queries}

    def review(self, run_dir: Path) -> dict[str, Any]:
        """Read the script as a viewer who knows nothing (one Claude call) and save ``review.json``.

        Nothing is rewritten here (see :meth:`rewrite_points`): the person decides. The reading is not part of any
        stage fingerprint: reading again never makes a validated stage « à revalider ».
        """
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "review"):
            raw = self._load_script(run_dir)
            events.step("review", "started")
            try:
                with costs.context(run_dir, "script"):
                    record = self.reviewer.record(raw, run_dir)
            except Exception as e:
                events.step("review", "failed", error=str(e))
                raise
            detail = f"{len(record.review.issues)} point(s) flou(s)" if record.has_findings else "rien à signaler"
            events.step("review", "done", detail=detail)
            return record.model_dump()

    def rewrite_points(self, run_dir: Path, instructions: str = "", include_points: bool = True) -> dict[str, Any]:
        """Propose a rewrite (one call, ``rewrite.json``): the points of the last reading, the person's own
        instructions, or both. Nothing is applied.

        Raises:
            ValueError: with nothing to ask for, or instructions too long (French message).
        """
        from .app.hook_choice import read_choice

        run_dir = run_dir.resolve()
        instructions = instructions.strip()
        if len(instructions) > MAX_INSTRUCTIONS:
            raise ValueError(f"La consigne fait plus de {MAX_INSTRUCTIONS} caractères : raccourcissez-la.")
        with events.listening(self.on_event), run_lock(run_dir, "review"):
            raw = self._load_script(run_dir)
            record = ReviewRecord.load(run_dir / rs.REVIEW)
            current = record is not None and record.texts_hash == texts_hash(raw)
            review = record.review if include_points and current and record and record.has_findings else None
            if review is None and not instructions:
                if not current:
                    raise ValueError("Pas de relecture à jour : lancez « Relire » d'abord, ou écrivez une consigne.")
                raise ValueError("La relecture n'a rien signalé : il n'y a rien à réécrire sans consigne.")
            state = RunState.load(run_dir)
            settings = run_settings(state, self.settings)
            script = load_script(raw)
            events.step("rewrite", "started")
            with costs.context(run_dir, "script"):
                answer = ScriptGenerator(settings).rewrite_points(
                    script, review, state.topic, state.brief, instructions, **self._own_idea(state)
                )
            if answer is None:
                events.step("rewrite", "failed", error="la réécriture a échoué")
                raise ValueError("La réécriture a échoué : réessayez.")
            flagged = review is not None and any(issue.scene == 0 for issue in review.issues)
            proposal = build_proposal(raw, answer, instructions, read_choice(run_dir) is not None, flagged)
            old_problems = validate_script(script, settings, require_motion=True)
            new = load_script(apply_rewrite(raw, proposal.scenes))
            added = [p for p in validate_script(new, settings, require_motion=True) if p not in old_problems]
            if added:
                proposal = Rewrite(refused="règles non respectées : " + " ; ".join(added), instructions=instructions)
            write_json_atomic(run_dir / REWRITE, proposal.model_dump())
            events.step("rewrite", "done", detail=proposal.refused or f"{len(proposal.scenes)} scène(s) proposée(s)")
            return proposal.model_dump()

    def proofread(self, run_dir: Path) -> dict[str, Any]:
        """Propose spelling and grammar corrections (one call, ``proofreading.json``). Nothing is changed (#303)."""
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "proofread"):
            raw = self._load_script(run_dir)
            events.step("proofread", "started")
            try:
                with costs.context(run_dir, "script"):
                    record = Proofreader(LLMClient(self.settings), self.settings).check(raw, run_dir)
            except Exception as e:
                events.step("proofread", "failed", error=str(e))
                raise
            found = len(record.fixes)
            events.step("proofread", "done", detail=f"{found} proposition(s)" if found else "aucune faute trouvée")
            return record.model_dump()

    def thumbnail(
        self, run_dir: Path, scene: int | None = None, style: str | None = None, title: str | None = None
    ) -> dict[str, Any]:
        """Make ``cover.png`` (#424). Free and local; ``None`` keeps the saved choice, ``auto`` the automatic style."""
        from .motion2d.thumbnail import create
        from .publishing import cover

        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "thumbnail"):
            events.step("thumbnail", "started")
            try:
                script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
                saved = cover.read_choices(run_dir).model_dump()
                changes = {"scene": scene, "style": None if style == "auto" else style, "text": title}
                saved.update({k: v for k, v in changes.items() if v is not None})
                if style == "auto":
                    saved["style"] = None
                choices = cover.Choices.model_validate(saved)
                cover.save_choices(run_dir, choices)
                target = create(run_dir, script, choices)
            except (OSError, ValueError) as e:
                events.step("thumbnail", "failed", error=str(e))
                raise
            events.step("thumbnail", "done", detail=target.name)
            return {"ok": True, "file": target.name}

    def shot_review(self, run_dir: Path) -> dict[str, Any]:
        """Read the images again (#434): writes ``shot_review.json``. Nothing is applied nor drawn."""
        from .shot_review import ShotReviewer

        run_dir = run_dir.resolve()
        settings = rs.settings_of_run(run_dir, self.settings)
        with events.listening(self.on_event), run_lock(run_dir, "shots"):
            script = load_script(self._load_script(run_dir))
            events.step("shots", "started")
            try:
                with costs.context(run_dir, "script"):
                    result = ShotReviewer(settings).review(run_dir, script)
            except Exception as e:
                events.step("shots", "failed", error=str(e))
                raise
            weak = sum(not s.strong for s in result.scenes)
            events.step("shots", "done", detail=f"{weak} image(s) à renforcer")
            return {"weak": weak, **result.model_dump(mode="json")}

    def titles(self, run_dir: Path) -> dict[str, Any]:
        """Propose titles and thumbnail texts (#425): writes ``titles.json``, the script is never touched."""
        from .title_engine import TitleError, run_titles

        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "titles"):
            events.step("titles", "started")
            try:
                result = run_titles(run_dir, self.settings)
            except TitleError as e:
                events.step("titles", "failed", error=str(e))
                raise
            events.step("titles", "done", detail=f"{len(result.finalists)} proposition(s)")
            return {"ok": True, **result.model_dump()}

    def hook(self, run_dir: Path) -> dict[str, Any]:
        """Find the hooks of a run (candidates, filters, judges, ranking) and write ``hook.json`` (#188).

        The script is never touched. A failure of the engine is a warning with ``ok: False``, not an error: it never
        blocks anything else.
        """
        from .hook_engine import HookError, run_hook

        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "hook"):
            events.step("hook", "started")
            try:
                result = run_hook(run_dir, self.settings)
            except HookError as e:
                logger.warning(f"Accroche : {e} Le script n'a pas été modifié.")
                events.step("hook", "failed", error=str(e))
                return {"ok": False, "warning": str(e)}
            detail = "sujet faible" if result.weak_subject else f"{len(result.finalists)} finaliste(s)"
            events.step("hook", "done", detail=detail)
            return {"ok": True, **result.model_dump()}

    def validate(self, run_dir: Path, stage: str, accept_factcheck: bool = False) -> list[validation.StageState]:
        """Mark ``stage`` as validated by the person (see :mod:`.validation`), under the run lock."""
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "validate"):
            states = validation.validate_stage(run_dir, self.settings, stage, accept_factcheck)
        logger.success(f"Étape « {validation.LABELS[stage]} » validée.")
        return states

    def force_validate(self, run_dir: Path, stage: str, accept_factcheck: bool = False) -> validation.ForceResult:
        """``validate --force`` (see :func:`.validation.force_stage`), under the run lock."""
        run_dir = run_dir.resolve()
        with events.listening(self.on_event), run_lock(run_dir, "validate"):
            result = validation.force_stage(run_dir, self.settings, stage, accept_factcheck)
        names = ", ".join(validation.LABELS[name] for name in result.forced) or "aucune"
        logger.warning(f"Étapes validées de force : {names}. Le forçage ne répare rien : vérifiez la vidéo.")
        return result

    def status_data(self, run_dir: Path) -> dict[str, Any]:
        """Full state of a run, as plain data (``video-gen status --json``).

        Paths are relative to the run folder, except ``path`` (where the run is now).
        """
        run_dir = run_dir.resolve()
        state = RunState.load(run_dir)
        from .run_lock import is_locked

        estimate = clips_estimate(run_dir, self.settings) if self.settings.clips.enabled else None
        return {
            "run": run_dir.name,
            "path": str(run_dir),
            "locked": is_locked(run_dir),
            **state.model_dump(mode="json"),
            "files": {name: (run_dir / name).exists() for name in (rs.SCRIPT, rs.VOICE, rs.CAPTIONS, rs.FINAL)},
            "checklist": [item.model_dump() for item in validation_checklist(run_dir, self.settings)],
            "clips_estimate": estimate.model_dump() if estimate else None,
            "stages": [view.model_dump() for view in validation.stage_states(run_dir, self.settings)],
            "data_dir": str(data_root()),
            "settings_source": self.settings.source,
            "settings_from_app": list(self.settings.from_app),
        }

    def status(self, run_dir: Path) -> str:
        """Return a human-readable summary of a run."""
        run_dir = run_dir.resolve()
        state = RunState.load(run_dir)
        lines = [f"Run    : {run_dir}", f"Sujet  : {state.topic}"]
        if state.brief:
            lines.append(f"Angle  : {state.brief}")
        if state.angle:
            lines.append(f"Angle  : {state.angle}")
        if state.context:
            lines.append(f"Contexte : {state.context}")
        lines.append("")
        for name in rs.STEPS:
            record = state.steps.get(name)
            if record is None:
                continue
            line = f"  {name:<9} {record.status:<8}"
            if record.detail:
                line += f" {record.detail}"
            if record.error:
                line += f" — erreur : {record.error}"
            lines.append(line)
        for platform, publication in state.published.items():
            lines.append(f"  publié    {platform:<9} {publication.at} {publication.url or publication.status}")
        lines += ["", "Étapes (comme dans l'application) :"]
        for view in validation.stage_states(run_dir, self.settings):
            line = f"  {view.label:<13} {_STATE_NAMES.get(view.status, view.status):<12}"
            if view.validated_at and view.status in ("validated", "stale"):
                line += f" validée le {view.validated_at[:10]}"
            if view.forced:
                line += " (validée de force)"
            note = view.stale_reason or view.error
            lines.append((line + (f" — {note}" if note else "")).rstrip())
        lines += ["", f"Dossier de données : {data_root()}"]
        if self.settings.source:
            lines.append(f"Réglages : {self.settings.source}")
        if self.settings.from_app:
            lines.append(f"Réglage pris dans settings.json : {', '.join(self.settings.from_app)}")
        return "\n".join(lines)

    # --------------------------------------------------------------------- steps

    @staticmethod
    def _own_duration(state: RunState) -> dict[str, Any]:
        """``duration=`` for the generator, only when the video has its own (the settings' one otherwise)."""
        return {} if state.target_duration is None else {"duration": state.target_duration}

    @staticmethod
    def _own_idea(state: RunState) -> dict[str, Any]:
        """``idea=`` for the generator, only when the video has one."""
        idea = Idea(state.angle, state.context, state.emotion)
        return {} if idea == Idea() else {"idea": idea}

    def _step_script(self, run_dir: Path, state: RunState, force: bool) -> dict[str, Any]:
        path = run_dir / rs.SCRIPT
        if path.exists() and not force:
            # Never overwritten automatically: it may contain the user's edits.
            script = self._load_script(run_dir)
            self._record(run_dir, state, "script", "done", detail=f"{len(script['scenes'])} scènes")
            return script
        return self._run_step(
            run_dir,
            state,
            "script",
            lambda: self.script_gen.generate(
                state.topic, path, brief=state.brief, **self._own_duration(state), **self._own_idea(state)
            ),
            lambda script: f"{len(script['scenes'])} scènes",
        )

    def _step_factcheck(
        self, run_dir: Path, state: RunState, script: dict[str, Any], force: bool, accept: bool
    ) -> FactCheckReport | None:
        if not self.settings.factcheck.enabled:
            self._record(run_dir, state, "factcheck", "done", detail="désactivé")
            return None

        path = run_dir / rs.FACTCHECK
        report = FactCheckReport.load(path) if path.exists() else None
        if force or report is None or report.script_hash != script_hash(script):
            # Only a changed text or claim triggers a new (paid) web search, and only for the scenes that changed.
            # A forced check (``regenerate factcheck``) is complete: the way out when a full check is wanted.
            previous = None if force else report
            report = self._run_step(
                run_dir, state, "factcheck", lambda: self.fact_checker.check(script, previous), lambda _: "vérifié"
            )
            assert report is not None
        if accept:
            report.accepted_by_user = True
        report.save(path)
        (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")

        for check in report.doubtful_claims:
            logger.warning(
                f"Scène {check.scene}, {VERDICT_LABELS[check.verdict]} : {check.claim} — {check.explanation}"
            )
        detail = (
            f"{len(report.checks)} affirmations, {len(report.false_claims)} fausses, "
            f"{len(report.doubtful_claims)} douteuses"
        )
        if report.false_claims and self.settings.factcheck.block_on_false and not report.accepted_by_user:
            lines = [f"scène {c.scene} : {c.claim} — {c.explanation}" for c in report.false_claims]
            message = (
                "Affirmations jugées fausses :\n  "
                + "\n  ".join(lines)
                + f"\nCorrigez script.json (détails et sources dans {rs.FACTCHECK_REPORT}), puis : video-gen resume "
                f"{run_dir}\nOu, si vous maintenez le texte : video-gen resume {run_dir} --accept-factcheck"
            )
            self._record(run_dir, state, "factcheck", "failed", detail=detail, error="affirmations fausses")
            raise FactCheckBlocked(message)
        if report.accepted_by_user and report.false_claims:
            detail += " (acceptées)"
        self._record(run_dir, state, "factcheck", "done", detail=detail)
        return report

    def _step_voice(
        self,
        run_dir: Path,
        state: RunState,
        texts: list[str],
        force: set[int],
        beats: list[str | None] | None = None,
    ) -> Timeline:
        def run() -> Timeline:
            timeline = self.voice_gen.generate(texts, run_dir / rs.VOICE_DIR, run_dir / rs.VOICE, force, beats)
            timeline.save(run_dir / rs.TIMELINE)
            return timeline

        return self._run_step(run_dir, state, "voice", run, lambda t: f"{t.voice_engine}, {t.duration:.1f}s")

    def _step_visuals(
        self, run_dir: Path, state: RunState, script: dict[str, Any], force: set[int], cast_only: bool = False
    ) -> list[Path | None]:
        if cast_only:
            # Only the characters: the step stays « pending » until the key frames are drawn too.
            events.step("visuals", "started")
            try:
                with costs.context(run_dir, "visuals"):
                    self.visuals.generate(script, run_dir / rs.VISUALS_DIR, force, cast_only=True)
            except Exception as e:
                self._record(run_dir, state, "visuals", "failed", error=str(e))
                logger.error(f"Étape visuals en échec. Corrigez puis lancez : video-gen resume {run_dir}")
                raise
            self._record(run_dir, state, "visuals", "pending", detail="personnages seuls, images clés à dessiner")
            return []
        return self._run_step(
            run_dir,
            state,
            "visuals",
            lambda: self.visuals.generate(script, run_dir / rs.VISUALS_DIR, force),
            lambda paths: f"{sum(p is not None for p in paths)} images clés",
        )

    def _step_clips(
        self,
        run_dir: Path,
        state: RunState,
        timeline: Timeline,
        visuals: list[Path | None],
        force: set[int],
        only: set[int] | None = None,
        model: ClipModel | None = None,
    ) -> list[Path | None]:
        if not self.settings.clips.enabled:
            self._record(run_dir, state, "clips", "done", detail="désactivés (images fixes)")
            return [None] * len(visuals)
        script = self._load_script(run_dir)
        durations = [scene.duration for scene in timeline.scenes]
        return self._run_step(
            run_dir,
            state,
            "clips",
            lambda: self.clips.generate(script, visuals, durations, run_dir / rs.CLIPS_DIR, force, only, model),
            lambda paths: f"{sum(p is not None for p in paths)}/{len(paths)} clips",
        )

    @staticmethod
    def _raw_scenes(run_dir: Path) -> list[dict[str, Any]]:
        """The scenes of ``script.json`` as written (tolerant: none when the file is missing or broken)."""
        try:
            scenes = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")).get("scenes", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [scene for scene in scenes if isinstance(scene, dict)]

    @staticmethod
    def _essential_scenes(run_dir: Path) -> set[int]:
        """The scenes that say an essential piece of information (tolerant: none when the script has no essentials)."""
        try:
            essentials = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")).get("essentials", [])
            return {
                int(i)
                for item in essentials
                if isinstance(item, dict)
                for i in item.get("scenes", [])
                if isinstance(i, int)
            }
        except (OSError, ValueError, AttributeError, TypeError):
            return set()

    def _step_captions(self, run_dir: Path, state: RunState, timeline: Timeline) -> Path:
        # Cheap and fully derived from the timeline: always rebuilt.
        return self._run_step(
            run_dir,
            state,
            "captions",
            lambda: self.captions.generate(timeline, run_dir / rs.CAPTIONS, self._raw_scenes(run_dir)),
            lambda _: f"{len(timeline.words)} mots",
        )

    def _run_step(
        self, run_dir: Path, state: RunState, name: str, action: Callable[[], T], describe: Callable[[T], str]
    ) -> T:
        """Run one step and record its outcome in the manifest, even on failure."""
        events.step(name, "started")
        try:
            with costs.context(run_dir, name):
                result = action()
        except Exception as e:
            self._record(run_dir, state, name, "failed", error=str(e))
            logger.error(f"Étape {name} en échec. Corrigez puis lancez : video-gen resume {run_dir}")
            raise
        self._record(run_dir, state, name, "done", detail=describe(result))
        return result

    @staticmethod
    def _record(
        run_dir: Path,
        state: RunState,
        name: str,
        status: rs.StepStatus,
        *,
        detail: str | None = None,
        error: str | None = None,
    ) -> None:
        """Write a step's outcome to the manifest and tell the listeners."""
        state.mark(name, status, detail=detail, error=error)
        state.save(run_dir)
        events.step(name, status, detail=detail, error=error)

    # ------------------------------------------------------------------- helpers

    @staticmethod
    def _scenes(force: dict[str, set[int] | None], step: str, count: int) -> set[int]:
        if step not in force:
            return set()
        scenes = force[step]
        return set(range(count)) if scenes is None else scenes

    @staticmethod
    def _load_script(run_dir: Path) -> dict[str, Any]:
        path = run_dir / rs.SCRIPT
        try:
            script = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"{path} n'est pas un JSON valide : {e}") from e
        if not isinstance(script, dict) or not script.get("scenes"):
            raise ValueError(f"{path} ne contient aucune scène")
        for i, scene in enumerate(script["scenes"]):
            if not isinstance(scene, dict) or not str(scene.get("text", "")).strip():
                raise ValueError(f"{path} : la scène {i} n'a pas de texte")
        return script

    def _print_validation_checklist(self, run_dir: Path, timeline: Timeline) -> None:
        print("\n" + "=" * 60)
        print("VALIDATION HUMAINE REQUISE")
        print("=" * 60)
        print(f"Dossier : {run_dir}")
        print(f"Durée   : {timeline.duration:.1f}s ({len(timeline.scenes)} scènes, voix {timeline.voice_engine})")
        print("Vérifiez :")
        for n, item in enumerate(validation_checklist(run_dir, self.settings), 1):
            print(f"  {n}. {item.label}")
            if item.detail:
                print(f"     {item.detail}")
        print("\nPour corriger :")
        print("  - modifiez script.json (texte, shot ou look) : seules les scènes modifiées seront refaites")
        print("  - remplacez une image à la main : visuals/scene_03.png, ou un personnage : visuals/cast/ID.png")
        print("  - supprimez visuals/cast/ID.png pour redessiner un personnage et tous ses plans")
        print(f"  - video-gen regenerate {run_dir} voice --scene 3   (ou visuals, captions, script)")
        print("\nUne fois validé, lancez :")
        print(f"  video-gen assemble {run_dir}")
        estimate = clips_estimate(run_dir, self.settings, timeline=timeline) if self.settings.clips.enabled else None
        if estimate is not None:
            print(
                f"  (anime d'abord les {estimate.scenes} images clés avec {estimate.model} "
                f"via {estimate.provider} : "
                f"{estimate.seconds} s, ~{estimate.dollars:.2f} $ ; video-gen animate pour les clips seuls)"
            )
        print("=" * 60 + "\n")
