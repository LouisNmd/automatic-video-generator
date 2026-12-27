"""All in one go (#527): from the first stage not passed to the assembled video, without stopping for review.

It only chains the existing steps, in one process, under one run lock. Each stage it passes is recorded as
validated « automatically, not reviewed »; what deserves a look is listed in ``auto.json``. A stage the person
validated, a hook they chose, a picture they dropped or a clip they paid for is never redone. It never animates a
clip, never publishes and never uses ``accept_factcheck``.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from loguru import logger

from ..connectors.awake import keep_awake
from ..core import events
from ..core import run_state as rs
from ..core.config import Settings, missing_setting
from ..core.files import read_json
from ..core.run_files import read_script
from ..core.run_lock import run_lock
from ..engines.factcheck.fact_checker import FactCheckReport
from ..engines.hook.choice import read_choice, reverification
from ..engines.hook.models import HookResult
from ..engines.titles.title_engine import read_titles
from ..engines.voice.voice_generator import TAKE_DATA
from . import assembled, auto_facts, hook_choice
from .auto_facts import AutoStopped
from .auto_state import AutoState, total_cost
from .pipeline import FactCheckBlocked, Pipeline
from .planning import plan_auto
from .readiness import readiness, scene_names
from .stage_gestures import start_without_clip_if_none
from .validation import StageState, stage_states, validate_stage

#: The steps shown (« Étape 5 sur 10 : Voix »). ``diagram`` and ``titles`` are not stages of the stepper.
STEPS: tuple[tuple[str, str], ...] = (
    ("script", "Script"),
    ("factcheck", "Vérification"),
    ("hook", "Accroche"),
    ("voice", "Voix"),
    ("mood", "Ambiance"),
    ("cast", "Personnages"),
    ("keyframes", "Scènes"),
    ("diagram", "Schéma animé"),
    ("assemble", "Assemblage"),
    ("titles", "Titres"),
)

#: Refusals of an account: asking the same thing again cannot work.
_NO_RETRY_STATUS = (401, 402, 403)


def _account_problem(error: Exception) -> bool:
    return getattr(error, "status_code", None) in _NO_RETRY_STATUS or " manquant" in str(error)


def _attempt(label: str, task: Callable[[], object]) -> None:
    """Run ``task``; on a failure run it once more (it reuses what is already done).

    A missing key or an empty account is not retried. The billed calls of both tries are in ``costs.jsonl``.
    """
    for last in (False, True):
        try:
            task()
            return
        except (AutoStopped, FactCheckBlocked):
            raise
        except Exception as e:
            if last or _account_problem(e):
                raise AutoStopped(f"« {label} » a échoué : {e}") from e
            logger.warning(f"{label} : {e} Nouvel essai.")


class AutoRun:
    def __init__(self, pipeline: Pipeline, run_dir: Path) -> None:
        self.pipeline = pipeline
        self.run_dir = run_dir.resolve()
        self.state = AutoState()

    @property
    def settings(self) -> Settings:
        return rs.settings_of_run(self.run_dir, self.pipeline.settings)

    def run(self) -> AutoState:
        """Raises ``AutoStopped`` (also written in ``auto.json``) when the chain cannot go on."""
        with events.listening(self.pipeline.on_event), run_lock(self.run_dir, "auto"), keep_awake():
            self._start()
            try:
                self._check_keys()
                for number, (step, label) in enumerate(STEPS, start=1):
                    self._enter(number, step, label)
                    getattr(self, f"_{step}")()
                    self._update()
            except Exception as e:  # whatever it is, ``auto.json`` says where and why
                self.state.state, self.state.stop_step, self.state.stop_reason = "stopped", self.state.step, str(e)
                self._update()
                if isinstance(e, AutoStopped):
                    raise
                raise AutoStopped(str(e)) from e
            self.state.state = "done"
            self._update()
        logger.success(f"Vidéo prête, non relue : {self.run_dir / rs.FINAL}")
        for item in self.state.review:
            where = "" if item.scene is None else f"scène {item.scene + 1}, "
            logger.warning(f"À revoir ({where}{item.cause}) : {item.text}")
        return self.state

    def _start(self) -> None:
        """A new chain, or the rest of one that stopped: its start cost, « à revoir » list and spending are kept."""
        total = total_cost(self.run_dir)
        before = AutoState.load(self.run_dir)
        if before is not None and before.state != "done":
            self.state = before.model_copy(update={"state": "running", "stop_step": "", "stop_reason": ""})
        else:
            self.state = AutoState(base_usd=total)
        plan = plan_auto(self.run_dir, self.pipeline.settings)
        spent = total - self.state.base_usd
        self.state.quote_low = round(spent + plan.usd_low, 4)
        self.state.quote_high = round(spent + plan.usd_high, 4)
        self.state.steps = len(STEPS)
        self._update()

    def _enter(self, number: int, step: str, label: str) -> None:
        self.state.step, self.state.step_label, self.state.step_number = step, label, number
        self._update()
        events.progress("auto", f"Étape {number} sur {len(STEPS)} : {label}", phase=step)

    def _update(self) -> None:
        self.state.spend(self.run_dir)
        self.state.save(self.run_dir)

    def _check_keys(self) -> None:
        """Before anything is paid: the keys the stages still to make need."""
        settings, views = self.settings, self._views()
        todo = {name for name, view in views.items() if view.status not in ("validated", "skipped")}
        missing = []
        if todo & {"script", "factcheck", "hook"} and not settings.anthropic_api_key:
            missing.append("ANTHROPIC_API_KEY")
        if "voice" in todo and settings.use_elevenlabs and not settings.elevenlabs_api_key:
            missing.append("ELEVENLABS_API_KEY")
        if todo & {"cast", "keyframes"} and not settings.gemini_api_key:
            missing.append("GEMINI_API_KEY")
        if missing:
            raise AutoStopped(" ".join(missing_setting(name) for name in missing))

    # ----------------------------------------------------------------- shared

    def _views(self) -> dict[str, StageState]:
        return {view.stage: view for view in stage_states(self.run_dir, self.settings)}

    def _passed(self, stage: str) -> bool:
        """Already validated (by the person or by an earlier start) or not for this video: nothing is redone."""
        return self._views()[stage].status in ("validated", "skipped")

    def _validate(self, stage: str) -> None:
        """Record ``stage`` as made automatically; a stage that does not apply needs nothing."""
        if self._views()[stage].status == "skipped":
            return
        try:
            validate_stage(self.run_dir, self.settings, stage, auto=True)
        except ValueError as e:
            raise AutoStopped(str(e)) from e

    def _resume(self, until: str) -> None:
        self.pipeline.resume(self.run_dir, until=until)

    # ------------------------------------------------------------------ steps

    def _script(self) -> None:
        if not self._passed("script"):
            _attempt("Script", lambda: self._resume("script"))
            self._validate("script")

    def _factcheck(self) -> None:
        if self._passed("factcheck"):
            return

        def check() -> None:
            # Blocked: the report is saved, the false claims are read from it.
            with suppress(FactCheckBlocked):
                self._resume("factcheck")

        _attempt("Vérification", check)
        if self._false_claims():
            _attempt("Correction", lambda: auto_facts.correct(self.settings, self.run_dir, self.state))
            _attempt("Vérification", check)
            if still := self._false_claims():
                raise AutoStopped(
                    "Après correction, des affirmations restent jugées fausses : " + " ".join(still) + " Rien n'a "
                    "été payé pour la voix ni les images : corrigez à l'étape Vérification."
                )
        report = FactCheckReport.load(self.run_dir / rs.FACTCHECK)
        for claim in [] if report is None else report.checks:
            if claim.verdict in ("doubtful", "unverified"):
                word = "douteux" if claim.verdict == "doubtful" else "non vérifié"
                self.state.add("factcheck", f"« {claim.claim} » ({word}) {claim.explanation}", word, claim.scene)
        self._validate("factcheck")

    def _false_claims(self) -> list[str]:
        report = FactCheckReport.load(self.run_dir / rs.FACTCHECK)
        if report is None or report.accepted_by_user:
            return []
        return [f"Scène {c.scene + 1} : « {c.claim} »." for c in report.false_claims]

    def _hook(self) -> None:
        """The first finalist, with only the edits it cannot do without; otherwise the script's own hook."""
        if self._passed("hook"):
            return
        choice = read_choice(self.run_dir)
        if choice is None:
            self._choose_hook()
        elif reverification(self.run_dir, choice).status == "pending":
            _attempt("Accroche", lambda: self._resume("factcheck"))
        self._validate("hook")

    def _choose_hook(self) -> None:
        def keep(why: str) -> None:
            hook_choice.choose(self.run_dir, self.settings, "current")
            self.state.add("hook", f"L'accroche du script est gardée : {why}", "accroche", 0)

        def search() -> None:
            found = self.pipeline.hook(self.run_dir)
            if not found.get("ok"):
                raise ValueError(str(found.get("warning")))

        result = HookResult.load(self.run_dir)
        if result is None:
            try:
                _attempt("Accroche", search)
            except AutoStopped as e:
                keep(str(e))
                return
            result = HookResult.load(self.run_dir)
        entry = None
        if result is not None and result.finalists:
            entry = next((e for e in result.entries if e.id == result.finalists[0]), None)
        if entry is None:
            keep("la recherche n'a rien retenu.")
            return
        try:
            views = hook_choice.edit_views(read_script(self.run_dir), entry)
            essential = [view.index for view in views if view.essential]
            hook_choice.choose(self.run_dir, self.settings, "finalist", entry.id, accepted_edits=essential)
            if reverification(self.run_dir, read_choice(self.run_dir)).status == "pending":
                _attempt("Accroche", lambda: self._resume("factcheck"))
        except (ValueError, AutoStopped, FactCheckBlocked) as e:
            why: str = str(e)
        else:
            found = reverification(self.run_dir, read_choice(self.run_dir))
            if found.status not in ("pending", "contested"):
                return
            why = " ".join(found.problems) or "ses faits n'ont pas pu être vérifiés."
        if read_choice(self.run_dir) is not None:
            hook_choice.revert(self.run_dir, self.settings)
        keep(why)

    def _voice(self) -> None:
        if self._passed("voice"):
            return
        _attempt("Voix", lambda: self._resume("voice"))
        cached = read_json(self.run_dir / rs.VOICE_DIR / TAKE_DATA)
        if self.settings.use_elevenlabs and not (isinstance(cached, dict) and cached.get("key")):
            self.state.add("voice", "La voix de secours (edge-tts) a été utilisée : écoutez-la.", "voix de secours")
        self._validate("voice")

    def _mood(self) -> None:
        if not self._passed("mood"):
            self._validate("mood")

    def _cast(self) -> None:
        if self._passed("cast"):
            return
        _attempt("Personnages", lambda: self._resume("cast"))
        self._validate("cast")
        if (view := self._views()["cast"]).status != "validated":
            raise AutoStopped(f"Il manque un personnage : {view.stale_reason or 'relancez « Personnages »'}.")

    def _keyframes(self) -> None:
        start_without_clip_if_none(self.run_dir)
        if self._passed("keyframes"):
            return

        def draw() -> None:
            self._resume("keyframes")
            self._draw_layers()

        _attempt("Scènes", draw)
        if missing := readiness(self.run_dir, self.settings).missing_images:
            raise AutoStopped(
                f"Il manque l'image de {scene_names(missing)} : dessinez à l'écran Scènes, puis reprenez. "
                "Les images faites sont gardées."
            )
        self._validate("keyframes")

    def _draw_layers(self) -> None:
        """The 2D drawings. One the check refused is used as it is and listed: it may have held back others, which
        are then drawn too.
        """
        # Late: it loads NumPy and OpenCV.
        from ..engines.images.layers.generator import LayerGenerator

        visuals = self.run_dir / rs.VISUALS_DIR
        for _ in range(3):
            self.pipeline.layers(self.run_dir)
            generator = LayerGenerator(self.settings)
            refused = {name: e for name, e in generator.load_index(visuals).layers.items() if e.refused}
            if not refused:
                return
            for name, entry in refused.items():
                generator.keep(read_script(self.run_dir), visuals, name)
                scenes: list[int | None] = [*entry.scenes] or [None]
                for scene in scenes:
                    why = " ".join(entry.refusals)
                    self.state.add("keyframes", f"Dessin refusé par le contrôle, utilisé : {why}", "dessin", scene)

    def _diagram(self) -> None:
        if self._passed("assemble"):
            return
        try:
            _attempt("Schéma animé", lambda: self.pipeline.prepare_diagram(self.run_dir))
        except AutoStopped as e:
            self.state.add("diagram", f"Le montage n'a que les images : {e}", "schéma animé")

    def _assemble(self) -> None:
        if self._passed("assemble"):
            return
        made = (self.run_dir / rs.FINAL).exists() and not assembled.why_outdated(self.run_dir, self.settings)[1]
        if not made:
            _attempt("Assemblage", lambda: self.pipeline.assemble(self.run_dir, existing=True))
        self._validate("assemble")

    def _titles(self) -> None:
        if read_titles(self.run_dir).searches:
            return
        try:
            _attempt("Titres", lambda: self.pipeline.titles(self.run_dir))
        except AutoStopped as e:
            self.state.add("titles", str(e), "titres")


def run_auto(pipeline: Pipeline, run_dir: Path) -> Path:
    AutoRun(pipeline, run_dir).run()
    return run_dir.resolve()
