"""Pipeline orchestrator: resumable steps and a human validation pause.

Steps run in order: script → voice → visuals → captions, then (after the
human check) assemble. Every step can be re-run: it reuses what is still
valid (unchanged scene text, unchanged visual query…) and only redoes what
changed or what is explicitly forced. Editing ``script.json`` and running
``resume`` or ``assemble`` is therefore enough to apply the edit.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from loguru import logger

from . import run_state as rs
from .assembler import Assembler
from .captions import CaptionsGenerator
from .config import Settings, project_path
from .fact_checker import VERDICT_LABELS, FactChecker, FactCheckReport, script_hash
from .run_state import RunState
from .script_generator import ScriptGenerator
from .timeline import Timeline
from .utils import create_run_directory
from .visuals import VisualsFetcher
from .voice_generator import VoiceGenerator

T = TypeVar("T")

#: Steps that can be forced with ``regenerate``.
REGENERABLE = ("script", "factcheck", "voice", "visuals", "captions")


class FactCheckBlocked(RuntimeError):
    """Raised when the fact-check found false claims and the user has not accepted them."""


class Pipeline:
    """Orchestrates the semi-automatic video generation pipeline."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._script_gen: ScriptGenerator | None = None
        self._fact_checker: FactChecker | None = None
        self.voice_gen = VoiceGenerator(settings)
        self.visuals = VisualsFetcher(settings)
        self.captions = CaptionsGenerator(settings)
        self.assembler = Assembler(settings)

    @property
    def script_gen(self) -> ScriptGenerator:
        # Created lazily: commands that do not write a script need no API key.
        if self._script_gen is None:
            self._script_gen = ScriptGenerator(self.settings)
        return self._script_gen

    @property
    def fact_checker(self) -> FactChecker:
        if self._fact_checker is None:
            self._fact_checker = FactChecker(self.settings)
        return self._fact_checker

    # ------------------------------------------------------------------ commands

    def generate_assets(self, topic: str) -> Path:
        """Create a run for ``topic``, generate every asset, then pause for validation."""
        run_dir = create_run_directory(self.settings.output_dir, topic)
        RunState(topic=topic).save(run_dir)
        logger.info(f"Starting asset generation in {run_dir}")
        self.resume(run_dir)
        return run_dir

    def resume(
        self,
        run_dir: Path,
        force: dict[str, set[int] | None] | None = None,
        accept_factcheck: bool = False,
    ) -> Path:
        """Bring every asset of ``run_dir`` up to date, then pause for validation.

        Args:
            force: step name → scene indexes to redo (``None`` = every scene).
            accept_factcheck: go on even if the fact-check found false claims.
        """
        run_dir = run_dir.resolve()
        timeline, _ = self._refresh(run_dir, force or {}, accept_factcheck)
        logger.success("Assets prêts. Validez-les avant l'assemblage.")
        self._print_validation_checklist(run_dir, timeline)
        return run_dir

    def assemble(self, run_dir: Path, accept_factcheck: bool = False) -> Path:
        """Apply any pending edit, then assemble the final video."""
        run_dir = run_dir.resolve()
        timeline, visuals = self._refresh(run_dir, {}, accept_factcheck)
        state = RunState.load(run_dir)

        music = project_path(self.settings.assembler.music_path)
        output = run_dir / rs.FINAL
        self._run_step(
            run_dir,
            state,
            "assemble",
            lambda: self.assembler.assemble(
                visuals,
                [scene.duration for scene in timeline.scenes],
                run_dir / rs.VOICE,
                run_dir / rs.CAPTIONS,
                output,
                music if music.exists() else None,
            ),
            lambda _: f"{timeline.duration:.1f}s",
        )
        logger.success(f"Vidéo finale prête : {output}")
        return output

    def _refresh(
        self, run_dir: Path, force: dict[str, set[int] | None], accept_factcheck: bool = False
    ) -> tuple[Timeline, list[Path]]:
        """Run every asset step; each one only redoes what changed or is forced."""
        state = RunState.load(run_dir)
        script = self._step_script(run_dir, state, "script" in force)
        self._step_factcheck(run_dir, state, script, "factcheck" in force, accept_factcheck)
        texts = [scene["text"] for scene in script["scenes"]]
        timeline = self._step_voice(run_dir, state, texts, self._scenes(force, "voice", len(texts)))
        visuals = self._step_visuals(run_dir, state, script["scenes"], self._scenes(force, "visuals", len(texts)))
        self._step_captions(run_dir, state, timeline)
        return timeline, visuals

    def status(self, run_dir: Path) -> str:
        """Return a human-readable summary of a run."""
        run_dir = run_dir.resolve()
        state = RunState.load(run_dir)
        lines = [f"Run    : {run_dir}", f"Sujet  : {state.topic}", ""]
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
        return "\n".join(lines)

    # --------------------------------------------------------------------- steps

    def _step_script(self, run_dir: Path, state: RunState, force: bool) -> dict[str, Any]:
        path = run_dir / rs.SCRIPT
        if path.exists() and not force:
            # Never overwritten automatically: it may contain the user's edits.
            script = self._load_script(run_dir)
            state.mark("script", "done", detail=f"{len(script['scenes'])} scènes")
            state.save(run_dir)
            return script
        return self._run_step(
            run_dir,
            state,
            "script",
            lambda: self.script_gen.generate(state.topic, path),
            lambda script: f"{len(script['scenes'])} scènes",
        )

    def _step_factcheck(
        self, run_dir: Path, state: RunState, script: dict[str, Any], force: bool, accept: bool
    ) -> FactCheckReport | None:
        if not self.settings.factcheck.enabled:
            state.mark("factcheck", "done", detail="désactivé")
            state.save(run_dir)
            return None

        path = run_dir / rs.FACTCHECK
        report = FactCheckReport.load(path) if path.exists() else None
        if force or report is None or report.script_hash != script_hash(script):
            # Only a changed text or claim triggers a new (paid) web search.
            report = self._run_step(
                run_dir, state, "factcheck", lambda: self.fact_checker.check(script), lambda _: "vérifié"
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
            state.mark("factcheck", "failed", detail=detail, error="affirmations fausses")
            state.save(run_dir)
            raise FactCheckBlocked(message)
        if report.accepted_by_user and report.false_claims:
            detail += " (acceptées)"
        state.mark("factcheck", "done", detail=detail)
        state.save(run_dir)
        return report

    def _step_voice(self, run_dir: Path, state: RunState, texts: list[str], force: set[int]) -> Timeline:
        def run() -> Timeline:
            timeline = self.voice_gen.generate(texts, run_dir / rs.VOICE_DIR, run_dir / rs.VOICE, force)
            timeline.save(run_dir / rs.TIMELINE)
            return timeline

        return self._run_step(run_dir, state, "voice", run, lambda t: f"{t.voice_engine}, {t.duration:.1f}s")

    def _step_visuals(
        self, run_dir: Path, state: RunState, scenes: list[dict[str, Any]], force: set[int]
    ) -> list[Path]:
        return self._run_step(
            run_dir,
            state,
            "visuals",
            lambda: self.visuals.fetch_for_scenes(scenes, run_dir / rs.VISUALS_DIR, force),
            lambda paths: f"{len(paths)} images",
        )

    def _step_captions(self, run_dir: Path, state: RunState, timeline: Timeline) -> Path:
        # Cheap and fully derived from the timeline: always rebuilt.
        return self._run_step(
            run_dir,
            state,
            "captions",
            lambda: self.captions.generate(timeline, run_dir / rs.CAPTIONS),
            lambda _: f"{len(timeline.words)} mots",
        )

    def _run_step(
        self, run_dir: Path, state: RunState, name: str, action: Callable[[], T], describe: Callable[[T], str]
    ) -> T:
        """Run one step and record its outcome in the manifest, even on failure."""
        try:
            result = action()
        except Exception as e:
            state.mark(name, "failed", error=str(e))
            state.save(run_dir)
            logger.error(f"Étape {name} en échec. Corrigez puis lancez : video-gen resume {run_dir}")
            raise
        state.mark(name, "done", detail=describe(result))
        state.save(run_dir)
        return result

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
            scene.setdefault("visual_query", "historical scene")
        return script

    @staticmethod
    def _print_validation_checklist(run_dir: Path, timeline: Timeline) -> None:
        print("\n" + "=" * 60)
        print("VALIDATION HUMAINE REQUISE")
        print("=" * 60)
        print(f"Dossier : {run_dir}")
        print(f"Durée   : {timeline.duration:.1f}s ({len(timeline.scenes)} scènes, voix {timeline.voice_engine})")
        print("Vérifiez :")
        print("  1. script.json → exactitude des faits + hook (voir factcheck.md)")
        print("  2. voice.mp3 → naturel et prononciation")
        print("  3. visuals/ → pertinence des images")
        print("  4. captions.ass → lisibilité et synchronisation")
        print("  5. Durée totale cible : 45-60 secondes")
        print("\nPour corriger :")
        print("  - modifiez script.json (texte ou visual_query) : seules les scènes modifiées seront refaites")
        print("  - remplacez une image à la main : visuals/scene_03.jpg (ou .png)")
        print(f"  - video-gen regenerate {run_dir} voice --scene 3   (ou visuals, captions, script)")
        print("\nUne fois validé, lancez :")
        print(f"  video-gen assemble {run_dir}")
        print("=" * 60 + "\n")
