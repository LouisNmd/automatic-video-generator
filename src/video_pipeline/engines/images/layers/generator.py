"""Draw, check and keep the layer drawings of the 2D engine (#179).

For every scene with a description (``staging``), the plan type (``staging.plan_recipes``) tells which drawing
is needed, one per scene (``specs.scene_specs``). It is drawn by Gemini with the video's style and the references
of the characters, checked automatically (``checks``), and its mark is computed (``marks``). A drawing is asked
**once** (#275): when the check refuses it, the drawing is kept all the same, in place,
with its reasons, and listed in the
« Dessins à vérifier » for the person to keep or redraw (the check is an opinion, never a lock). Nothing paid is ever
sent twice for the same answer: every drawing is written to the index the moment it is received, and a drawing is not
drawn again until the prompt changes, the user drops their own image, or a redraw is asked.

The drawing **is** the image of its scene (#475): it is written to ``visuals/scene_NN.png`` and the entry of the
drawing points there (``../scene_NN.png``). ``visuals/layers/`` only describes it (``index.json``, marks, beam).
A scene that already has an image is not drawn again, whatever the plan type: the image is taken as it is. An image
the user drops or restores becomes the drawing; its marks are its own. In a video made before this rule, a drawing
still lies in ``visuals/layers/``; the two are put together by ``scene_picture`` when the person acts on the scene.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from ....core import costs, drawings, events
from ....core.config import Settings, resource_path
from ....core.drawings import (
    IN_PLACE,
    LAYERS_DIR,
    MARKED_KINDS,
    LayerEntry,
    LayersIndex,
    load_marks,
    marks_path,
    swap_marks,
)
from ....core.files import write_text_atomic
from ....core.hashing import sha256_file
from ....core.run_files import load_script, scene_image
from ....core.script_models import Script
from ....core.staging import Recipe
from ..visuals import CAST_DIR, KeyframeGenerator, history
from ..visuals.ai_image import GeminiImageGenerator
from ..visuals.images import add_label
from ..visuals.models import COMPOSED, GENERATED, MANUAL, ImageEntry
from . import marks as marks_mod
from .refusals import KeepResult, RecheckResult, latest_measures, write_journal
from .report import LayersPlan, LayersReport
from .scene_files import IMAGE_SUFFIXES, drawing_of, layer_key, merge_scene, register
from .specs import LayerError, LayerSpec, planned_recipes, scene_specs

if TYPE_CHECKING:
    from .checks import Inspection

__all__ = ["LAYERS_DIR", "LayerGenerator", "LayersPlan", "LayersReport"]

#: Circuit breaker (#216): once this many drawings of one run could not be made at all (the call failed: refusal of
#: the service, network, missing reference), no new call is started. A drawing refused by our own checks is kept and
#: does not count (#275). Not a setting: a small, reversible choice.
MAX_FINAL_FAILURES = 4
#: Where first tries of drawings went before #275 (one try only now): old files stay there, never deleted.
REFUSED_DIR = "_refusés"


def _numbers(report: LayersReport, layer_id: str) -> str:
    """The displayed numbers (1-based) of the scenes that use a drawing, for the messages."""
    return ", ".join(str(i + 1) for i in report.scenes_of.get(layer_id, [])) or "?"


def find_cast(visuals_dir: Path, character_id: str) -> Path | None:
    for suffix in IMAGE_SUFFIXES:
        candidate = visuals_dir / CAST_DIR / f"{character_id}{suffix}"
        if candidate.exists():
            return candidate
    return None


class LayerGenerator:
    """Make the drawings of a run, one per scene, and never ask twice for the same one."""

    load_index = staticmethod(drawings.load_index)
    save_index = staticmethod(drawings.save_index)

    def __init__(self, settings: Settings, ai: GeminiImageGenerator | None = None) -> None:
        self.settings = settings
        self.ai = ai or GeminiImageGenerator(settings)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ what is needed

    @staticmethod
    def recipes(
        script: Script, visuals_dir: Path | None, override: dict[int, str] | None = None
    ) -> list[Recipe | None]:
        """The plan type of every scene: the table's choice, then the user's (``choices.json``), then ``override``.

        ``override`` lets the app ask « what would this plan need? » before storing the choice.
        """
        return planned_recipes(script, visuals_dir, override)

    def specs(
        self,
        raw_script: dict[str, Any],
        scenes: set[int] | None = None,
        visuals_dir: Path | None = None,
        override: dict[int, str] | None = None,
    ) -> tuple[list[LayerSpec], list[int], dict[int, str]]:
        """The drawings of the chosen scenes, one each, in their order.

        Returns:
            the specs, the scenes they come from, and the scenes that cannot be drawn with their reason.
        """
        script = load_script(raw_script)
        recipes = self.recipes(script, visuals_dir, override)
        merged: list[LayerSpec] = []
        used: list[int] = []
        unplayable: dict[int, str] = {}
        for i, recipe in enumerate(recipes):
            if recipe is None or (scenes is not None and i not in scenes):
                continue
            try:
                found = scene_specs(self.settings.visuals.style, script, i, recipe)
            except LayerError as e:
                unplayable[i] = str(e)
                continue
            used.append(i)
            merged += found
        return merged, used, unplayable

    def _model_key(self) -> str:
        return f"{self.ai.model}|{self.settings.visuals.image_size}"

    def _key(
        self, spec: LayerSpec, visuals_dir: Path, layers_dir: Path, index: LayersIndex, prompt: str | None = None
    ) -> str | None:
        """The key of a drawing, or None when a reference does not exist yet."""
        shas: list[str] = []
        for character_id in spec.cast:
            ref = find_cast(visuals_dir, character_id)
            if ref is None:
                return None
            shas.append(sha256_file(ref))
        return layer_key(self._model_key(), spec.prompt if prompt is None else prompt, *shas)

    def _decide(
        self,
        spec: LayerSpec,
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
        forced: set[str],
    ) -> str:
        """``draw``, ``keep``, ``manual`` (the person's own image) or ``adopt`` (the scene already has an image)."""
        entry = index.layers.get(spec.id)
        if spec.id in forced:
            return "draw"
        image = scene_image(visuals_dir, min(spec.scenes))
        if entry is None:
            if image is not None:
                return "adopt"  # one scene, one image (#475): changing how it is played never draws
            return "manual" if (layers_dir / spec.file).exists() else "draw"
        path = layers_dir / entry.file
        if entry is not None and entry.origin == "kept" and path.exists() and entry.sha256 == sha256_file(path):
            return "keep"  # the person kept it (#257): never drawn again by itself, only « Redessiner » replaces it
        if path.exists() and (entry.sha256 != sha256_file(path) or entry.origin == "manual"):
            return "manual"
        if not path.exists():
            return "adopt" if image is not None else "draw"
        key = self._key(spec, visuals_dir, layers_dir, index)
        if key is None or (
            entry.key != key
            and not (spec.former and entry.key == self._key(spec, visuals_dir, layers_dir, index, spec.former))
        ):
            return "draw"
        return "keep"  # a drawing « to check » is kept like another (#275): the person decides

    def plan(
        self,
        raw_script: dict[str, Any],
        visuals_dir: Path,
        scenes: set[int] | None = None,
        redraw: set[str] | None = None,
        override: dict[int, str] | None = None,
    ) -> LayersPlan:
        """What :meth:`generate` would do (nothing is drawn, nothing is written): for the confirmation of the app."""
        specs, used, unplayable = self.specs(raw_script, scenes, visuals_dir, override)
        layers_dir = visuals_dir / LAYERS_DIR
        index = self.load_index(visuals_dir)
        plan = LayersPlan(unplayable=unplayable, scenes=used)
        casts = {c for s in specs for c in s.cast}
        # A character whose reference image is missing blocks its drawings; the plan counts them as to draw.
        missing = {c for c in casts if find_cast(visuals_dir, c) is None}
        for spec in specs:
            decision = (
                "draw"
                if set(spec.cast) & missing
                else self._decide(spec, visuals_dir, layers_dir, index, redraw or set())
            )
            if decision == "draw":
                plan.new.append(spec.id)
            elif decision == "manual":
                plan.manual.append(spec.id)
            else:
                plan.reused.append(spec.id)
        return plan

    # ------------------------------------------------------------------ drawing

    def generate(
        self,
        raw_script: dict[str, Any],
        visuals_dir: Path,
        scenes: set[int] | None = None,
        redraw: set[str] | None = None,
    ) -> LayersReport:
        """Make the missing drawings, take the images already there and compute the marks.

        Args:
            raw_script: content of ``script.json``.
            visuals_dir: the run's ``visuals`` folder.
            scenes: the scenes to draw (None: every scene with a description).
            redraw: ids of drawings to draw again on purpose.

        Raises:
            RuntimeError: if some drawings were refused twice or could not be made; the others are kept.
        """
        specs, used, unplayable = self.specs(raw_script, scenes, visuals_dir)
        if not specs:
            return LayersReport(unplayable=unplayable)  # an old run, or nothing chosen: nothing is created
        layers_dir = visuals_dir / LAYERS_DIR
        layers_dir.mkdir(parents=True, exist_ok=True)
        forced = redraw or set()
        # A video made before #475: put the two pictures of a scene together before its image is replaced, one at a
        # time and before the index is read.
        before = self.load_index(visuals_dir)
        for spec in specs:
            if self._decide(spec, visuals_dir, layers_dir, before, forced) in ("draw", "adopt"):
                merge_scene(visuals_dir, min(spec.scenes))
        index = self.load_index(visuals_dir)
        report = LayersReport(unplayable=unplayable)
        report.scenes_of = {s.id: sorted(s.scenes) for s in specs}
        by_id = {s.id: s for s in specs}
        total = len(self.plan(raw_script, visuals_dir, scenes, redraw).new)  # for « dessin k / N »
        jobs: list[LayerSpec] = []
        for spec in specs:
            decision = self._decide(spec, visuals_dir, layers_dir, index, forced)
            if decision == "manual":
                self._adopt(spec, visuals_dir, index)
                report.manual.append(spec.id)
            elif decision == "adopt":
                self._adopt(spec, visuals_dir, index)
                report.reused.append(spec.id)
            elif decision == "draw":
                jobs.append(spec)
            else:
                report.reused.append(spec.id)
                entry = index.layers.get(spec.id)
                if entry is not None and entry.refused:
                    report.refused[spec.id] = entry.refusals
        self._run_jobs(jobs, raw_script, visuals_dir, layers_dir, index, report, total)
        self.save_index(visuals_dir, index)
        self._marks_pass(by_id, layers_dir, index)
        register(self.recipes(load_script(raw_script), visuals_dir), used, specs, visuals_dir, index)
        self.save_index(visuals_dir, index)
        report.flagged = self._flagged(report, layers_dir, index)
        logger.info(
            f"Dessins : {len(report.drawn)} dessinés, {len(report.reused) + len(report.manual)} réutilisés, "
            f"{len(report.refused)} refusés, {len(report.failed)} en échec"
        )
        events.emit("layers_report", **report.summary())
        if report.failed:
            lines = [f"{k} (scène {_numbers(report, k)} : {v})" for k, v in report.failed.items()]
            stop = ""
            if report.tripped:
                stop = (
                    f"Arrêt après {MAX_FINAL_FAILURES} dessins en échec (appels qui n'ont rien donné). "
                    f"{len(report.skipped)} dessins n'ont pas été lancés. Tout ce qui était fait est gardé. "
                )
            raise RuntimeError(
                stop
                + "Dessins non faits : "
                + " ; ".join(lines)
                + ". Relancez la commande : seuls les dessins manquants sont demandés. Vous pouvez aussi déposer "
                f"votre dessin à la place (nommé scene_NN, dans {visuals_dir})."
            )
        return report

    @staticmethod
    def _flagged(report: LayersReport, layers_dir: Path, index: LayersIndex) -> list[dict[str, Any]]:
        """The drawings to check (#275): refused by the check, kept all the same, not kept by the person."""
        found: list[dict[str, Any]] = []
        for layer_id, reasons in report.refused.items():
            entry = index.layers.get(layer_id)
            if entry is None or not entry.refused:
                continue
            found.append(
                {
                    "id": layer_id,
                    "scenes": [i + 1 for i in report.scenes_of.get(layer_id, entry.scenes)],
                    "reasons": list(reasons),
                    "measures": latest_measures(layers_dir, layer_id),
                }
            )
        return found

    def _count_final(self, report: LayersReport) -> None:
        """A drawing is definitely lost (to call with the lock held): open the circuit breaker at the limit."""
        if not report.tripped and len(report.failed) >= MAX_FINAL_FAILURES:
            report.tripped = True
            logger.error(f"Arrêt après {MAX_FINAL_FAILURES} dessins en échec : plus aucun nouvel appel")

    @staticmethod
    def _progress(report: LayersReport, total: int) -> None:
        """« dessin k / N » for the app (to call with the lock held); N counts the drawings to make."""
        done = len(report.drawn) + len(report.failed)
        events.progress("visuals", f"dessin {done} / {total}", phase="drawing")

    def _adopt(self, spec: LayerSpec, visuals_dir: Path, index: LayersIndex) -> None:
        """Take the image that is there as the drawing of the scene: free, its marks are its own.

        An image the person put there stays theirs (never drawn again by itself). A generated one is remembered with
        the request of the scene as it is now, so that a change of text or of character draws it again.
        """
        layers_dir = visuals_dir / LAYERS_DIR
        previous = index.layers.get(spec.id)
        number = min(spec.scenes)
        image = scene_image(visuals_dir, number)
        mine = layers_dir / (previous.file if previous else spec.file)
        if image is not None and (previous is None or not mine.is_file()):
            path, file = image, IN_PLACE + image.name
        else:
            path, file = mine, previous.file if previous else spec.file
        digest = sha256_file(path)
        shown = KeyframeGenerator.load_index(visuals_dir).scenes.get(str(number))
        made_by_the_person = previous is not None or shown is None or shown.kind == MANUAL or shown.sha256 != digest
        key = None if made_by_the_person else self._key(spec, visuals_dir, layers_dir, index)
        entry = LayerEntry(
            key=key or "",
            kind=spec.kind,
            file=file,
            origin="generated" if key else "manual",
            sha256=digest,
            prompt=spec.prompt,
            scenes=sorted(spec.scenes),
        )
        if previous is not None:
            entry.marks_key = previous.marks_key
            swap_marks(layers_dir, entry, previous.sha256, digest)
        elif (same := drawing_of(index, number)) is not None and same.sha256 == digest:
            entry.marks_key = same.marks_key  # another plan type of the same picture: its marks stay
        index.layers[spec.id] = entry

    def sync_scene(self, raw_script: dict[str, Any], visuals_dir: Path, scene: int) -> None:
        """Make the drawing of a scene follow its image, after the person changed one or the other (free).

        Nothing is drawn: a scene without an image waits for « Dessiner ». A video made before #475 gets its two
        pictures put together here (``merge_scene``).
        """
        merge_scene(visuals_dir, scene)
        specs, used, _ = self.specs(raw_script, {scene}, visuals_dir)
        if not specs or scene_image(visuals_dir, scene) is None:
            return
        layers_dir = visuals_dir / LAYERS_DIR
        layers_dir.mkdir(parents=True, exist_ok=True)
        index = self.load_index(visuals_dir)
        for spec in specs:
            entry = index.layers.get(spec.id)
            if entry is None:
                self._adopt(spec, visuals_dir, index)
                continue
            found = scene_image(visuals_dir, scene)
            assert found is not None
            if entry.file.startswith(IN_PLACE):
                entry.file = IN_PLACE + found.name
            if (layers_dir / entry.file).is_file() and entry.sha256 != sha256_file(layers_dir / entry.file):
                self._adopt(spec, visuals_dir, index)
        self._marks_pass({s.id: s for s in specs}, layers_dir, index)
        register(self.recipes(load_script(raw_script), visuals_dir), used, specs, visuals_dir, index)
        self.save_index(visuals_dir, index)

    def _run_jobs(
        self,
        jobs: list[LayerSpec],
        raw_script: dict[str, Any],
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
        report: LayersReport,
        total: int,
    ) -> None:
        if not jobs:
            return

        def run(spec: LayerSpec) -> None:
            with self._lock:
                if report.tripped:
                    # The breaker is open: this drawing is not started (calls already under way finish).
                    report.skipped.append(spec.id)
                    events.scene("visuals", spec.id, "failed", error="arrêt anticipé (disjoncteur)")
                    return
            events.scene("visuals", spec.id, "started")
            try:
                entry = self._draw(spec, raw_script, visuals_dir, layers_dir, index)
            except Exception as e:
                logger.error(f"{spec.id} : génération en échec ({e})")
                events.scene("visuals", spec.id, "failed", error=str(e))
                with self._lock:
                    report.failed[spec.id] = str(e)
                    self._count_final(report)
                return
            with self._lock:
                index.layers[spec.id] = entry
                self.save_index(visuals_dir, index)  # a paid drawing is never lost to a later failure
                report.drawn.append(spec.id)
                if entry.refused:
                    # Kept all the same (#275): the person decides in « Dessins à vérifier ».
                    report.refused[spec.id] = entry.refusals
                events.scene("visuals", spec.id, "done", detail=entry.file)
                self._progress(report, total)

        with ThreadPoolExecutor(max_workers=max(1, self.settings.visuals.max_workers)) as pool:
            list(pool.map(run, jobs))

    def _draw(
        self,
        spec: LayerSpec,
        raw_script: dict[str, Any],
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
    ) -> LayerEntry:
        """One drawing: one call, one check. A refused drawing is kept in place with its reasons (#275)."""
        references: list[Path] = []
        for character_id in spec.cast:
            ref = find_cast(visuals_dir, character_id)
            if ref is None:
                raise ValueError(f"image de référence manquante : {character_id} (dessinez d'abord les personnages)")
            references.append(ref)
        key = self._key(spec, visuals_dir, layers_dir, index)
        assert key is not None
        first_scene = min(spec.scenes)
        target = visuals_dir / f"scene_{first_scene:02d}.png"
        tmp = target.with_name(f"{target.stem}.new.png")
        with costs.scene(first_scene):
            self.ai.generate(spec.prompt, tmp, references)
        # Late: they load NumPy and OpenCV, which reading an index or a plan does not need.
        from ...motion2d.layer import load_bgr
        from .checks import inspect_layer

        img = load_bgr(tmp)
        inspected = inspect_layer(spec.kind, img)
        self._journal(layers_dir, spec, 1, inspected)
        hard = [r for r in inspected.refusals if not r.soft]
        if hard:
            reasons = "; ".join(r.french for r in hard)
            logger.warning(f"{spec.id} : refusé par le contrôle ({reasons}), gardé à vérifier")
        label = self.settings.visuals.label
        if label:
            labelled = target.with_name(target.stem + ".labelled.png")
            add_label(tmp, labelled, label, resource_path(self.settings.captions.fonts_dir))
            os.replace(labelled, tmp)
        with self._lock:  # the history is one file for the whole run
            shown = KeyframeGenerator.load_index(visuals_dir)
            history.archive(visuals_dir, target.with_suffix(""), shown.scenes.get(str(first_scene)))  # kept (#238)
            for suffix in IMAGE_SUFFIXES:
                target.with_suffix(suffix).unlink(missing_ok=True)
            os.replace(tmp, target)
            digest = sha256_file(target)
            # The key of the key frame of the same scene: shown as a still or filmed, it is kept until a text or a
            # character changes. Without one (a reference of the shot is missing), it is kept whatever happens.
            frame_key = KeyframeGenerator(self.settings).key_of(raw_script, visuals_dir, first_scene)
            kind = GENERATED if frame_key else COMPOSED
            shown.scenes[str(first_scene)] = ImageEntry(
                key=frame_key or "", file=target.name, kind=kind, sha256=digest, prompt=spec.prompt
            )
            KeyframeGenerator.save_index(visuals_dir, shown)
        entry = LayerEntry(
            key=key,
            kind=spec.kind,
            file=IN_PLACE + target.name,
            sha256=digest,
            prompt=spec.prompt,
            refusals=[r.french for r in hard],
            scenes=sorted(spec.scenes),
        )
        previous = index.layers.get(spec.id)
        if previous is not None:
            entry.marks_key = previous.marks_key
            swap_marks(layers_dir, entry, previous.sha256, digest)
        return entry

    def _journal(self, layers_dir: Path, spec: LayerSpec, attempt: int, inspected: Inspection) -> None:
        """Append one line to ``refusals.jsonl`` when a try had something to say: codes, reasons, measures (#257)."""
        if not inspected.refusals:
            return
        write_journal(
            layers_dir,
            {
                "layer": spec.id,
                "kind": spec.kind,
                "attempt": attempt,
                "date": datetime.now().isoformat(timespec="seconds"),
                "refusals": [{"code": r.code, "french": r.french, "soft": r.soft} for r in inspected.refusals],
                "measures": inspected.measures,
            },
            self._lock,
        )

    # ------------------------------------------------------------------ the person's side of a refusal (#257)

    def keep(self, raw_script: dict[str, Any], visuals_dir: Path, layer_id: str) -> KeepResult:
        """Keep a refused drawing as it is (free): the check becomes an opinion, not a lock.

        The drawing becomes ``kept``: usable, its marks computed like those of an accepted one, its reasons kept to be
        shown. It is never drawn again by ``generate``; only an explicit redraw replaces it (the old file goes to the
        history).

        Raises:
            ValueError: in French, when the drawing is unknown, has no file, or is not refused.
        """
        specs, _, _ = self.specs(raw_script, None, visuals_dir)
        by_id = {s.id: s for s in specs}
        layers_dir = visuals_dir / LAYERS_DIR
        index = self.load_index(visuals_dir)
        entry = index.layers.get(layer_id)
        if entry is None or layer_id not in by_id:
            raise ValueError(f"Dessin inconnu : {layer_id}")
        path = layers_dir / entry.file
        if not path.is_file():
            raise ValueError("Ce dessin n'a pas de fichier : il n'y a rien à garder.")
        if entry.origin != "kept":
            if not entry.refused:
                raise ValueError("Ce dessin n'est pas refusé par le contrôle : il n'y a rien à garder.")
            entry.origin = "kept"
            entry.sha256 = sha256_file(path)
            self.save_index(visuals_dir, index)
        warnings: list[str] = []
        self._marks_pass(by_id, layers_dir, index)
        found = load_marks(layers_dir, entry)
        if found is None and by_id[layer_id].kind in MARKED_KINDS:
            warnings.append(
                "Les repères de ce dessin n'ont pas pu être calculés : placez-les à la main dans le panneau."
            )
        self.save_index(visuals_dir, index)
        return KeepResult(layer=layer_id, warnings=warnings)

    def recheck(self, raw_script: dict[str, Any], visuals_dir: Path) -> RecheckResult:
        """Check the refused drawings again with the current rules, on the files already there (free, no call).

        A drawing that passes now becomes accepted; the others keep their refusal with the new reasons and
        measures. Drawings dropped (``manual``) or kept by the person are never touched.
        """
        # Late: they load NumPy and OpenCV.
        from ...motion2d.layer import load_bgr
        from .checks import inspect_layer

        specs, _, _ = self.specs(raw_script, None, visuals_dir)
        by_id = {s.id: s for s in specs}
        layers_dir = visuals_dir / LAYERS_DIR
        index = self.load_index(visuals_dir)
        result = RecheckResult()
        for spec in specs:
            entry = index.layers.get(spec.id)
            if entry is None or entry.origin != "generated" or not entry.refused:
                continue
            path = layers_dir / entry.file
            try:
                inspected = inspect_layer(spec.kind, load_bgr(path))
            except Exception as e:  # a missing or unreadable file: said, nothing is lost
                result.unreadable[spec.id] = str(e)
                continue
            hard = [r for r in inspected.refusals if not r.soft]
            if hard:
                self._journal(layers_dir, spec, 0, inspected)
                entry.refusals = [r.french for r in hard]
                result.still_refused[spec.id] = entry.refusals
            else:
                entry.refusals = []
                result.accepted.append(spec.id)
        self.save_index(visuals_dir, index)
        if result.accepted:
            self._marks_pass(by_id, layers_dir, index)
            self.save_index(visuals_dir, index)
        return result

    # ------------------------------------------------------------------ marks

    def _marks_pass(self, specs: dict[str, LayerSpec], layers_dir: Path, index: LayersIndex) -> None:
        """Compute the mark of every lit drawing that changed. A clicked mark is kept."""
        for spec in specs.values():
            entry = index.layers.get(spec.id)
            if spec.kind not in MARKED_KINDS or entry is None or not (layers_dir / entry.file).exists():
                continue
            key = layer_key(sha256_file(layers_dir / entry.file))
            if entry.marks_key == key and marks_path(layers_dir, entry).exists():
                continue
            try:
                fresh = marks_mod.light_marks(spec.side)
            except Exception as e:  # a drawing the analysis cannot read must not stop the others
                logger.warning(f"{spec.id} : repères non calculés ({e})")
                continue
            fresh = marks_mod.merge(fresh, load_marks(layers_dir, entry))
            write_text_atomic(marks_path(layers_dir, entry), fresh.model_dump_json(indent=2), make_parents=True)
            entry.marks_key = key

    # ------------------------------------------------------------------ files
