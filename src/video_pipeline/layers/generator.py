"""Draw, check and keep the layer drawings of the 2D engine (#179).

For every scene with a description (``staging``), the plan type (``staging.plan_recipes``) tells which drawings
are needed (``specs.scene_specs``). They are drawn by Gemini with the video's style and the references of the
characters, checked automatically (``checks``), and their marks are computed (``marks``). A drawing is asked **once**
(#275): when the check refuses it, the drawing is kept all the same, in place, with its reasons, and listed in the
« Dessins à vérifier » for the person to keep or redraw (the check is an opinion, never a lock). Nothing paid is ever
sent twice for the same answer: every drawing is written to the index the moment it is received, and a drawing is not
drawn again until the prompt changes, the user drops their own image, or a redraw is asked.

Files (``<run>/visuals/layers/``): ``index.json``, ``<name>.png``, ``<name>.marks.json``. Paths are relative.
A drawing the user drops in that folder always wins, even in the middle of a pair; its marks are recomputed.
At the end, a still image of each scene is composed from its layers for free (``compose``) and saved as the image
of the scene (``visuals/scene_NN.png``), unless the user dropped their own.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from loguru import logger

from .. import costs, events
from ..config import Settings, resource_path
from ..scene2d_choices import load_choices
from ..script_models import Script
from ..staging import RECIPE_LABELS, Recipe, plan_recipes
from ..visuals import CAST_DIR, KeyframeGenerator, history, load_script
from ..visuals.ai_image import GeminiImageGenerator
from ..visuals.images import add_label, sha256
from ..visuals.models import COMPOSED, MANUAL, ImageEntry
from . import marks as marks_mod
from .analysis import load_bgr, save_png
from .checks import Inspection, inspect_layer, inspect_pair, matte_of
from .compose import compose_still
from .models import LayerEntry, LayersIndex, Marks, SceneLayers
from .refusals import KeepResult, RecheckResult, latest_measures, write_journal
from .specs import CROWD_FAR, CROWD_NEAR, LayerError, LayerSpec, scene_specs

__all__ = ["LAYERS_DIR", "LayerGenerator", "LayersPlan", "LayersReport", "load_marks"]

LAYERS_DIR = "layers"
#: Circuit breaker (#216): once this many drawings of one run could not be made at all (the call failed: refusal of
#: the service, network, missing reference), no new call is started. A drawing refused by our own checks is kept and
#: does not count (#275). Not a setting: a small, reversible choice.
MAX_FINAL_FAILURES = 4
INDEX = "index.json"
#: Where first tries of drawings went before #275 (one try only now): old files stay there, never deleted.
REFUSED_DIR = "_refusés"
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def _key(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def marks_path(layers_dir: Path, entry: LayerEntry) -> Path:
    return layers_dir / (Path(entry.file).stem + ".marks.json")


def load_marks(layers_dir: Path, entry: LayerEntry) -> Marks | None:
    """The marks written next to a drawing, or None when there are none (yet)."""
    path = marks_path(layers_dir, entry)
    if not path.exists():
        return None
    return Marks.model_validate_json(path.read_text(encoding="utf-8"))


@dataclass
class LayersPlan:
    """What :meth:`LayerGenerator.generate` would do, without drawing nor writing anything."""

    #: Drawings to make (each may be asked again once if refused: ``extra`` more at most).
    new: list[str] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    #: Drawings dropped by the user: kept, their marks recomputed.
    manual: list[str] = field(default_factory=list)
    #: Refused drawings that wait for the user (not drawn again by themselves).
    waiting: list[str] = field(default_factory=list)
    #: Scenes the 2D engine cannot draw, with the reason (French).
    unplayable: dict[int, str] = field(default_factory=dict)
    #: Scenes of the plan (those with a description that can be drawn).
    scenes: list[int] = field(default_factory=list)
    #: For each new drawing: every scene of the whole script that uses it (0-based), and the drawing it is made from.
    used_by: dict[str, list[int]] = field(default_factory=dict)
    bases: dict[str, str] = field(default_factory=dict)

    @property
    def extra(self) -> int:
        """Drawings a second try could add: none since #275 (one call per drawing), kept for the callers."""
        return 0

    @property
    def per_scene(self) -> float:
        """New drawings per scene, to compare with the ceiling of 3 on average (one call per drawing)."""
        return len(self.new) / len(self.scenes) if self.scenes else 0.0

    def label(self) -> str:
        text = f"{len(self.new)} dessins en calques"
        if self.reused or self.manual:
            text += f" ({len(self.reused) + len(self.manual)} réutilisés)"
        return text


def _numbers(report: LayersReport, layer_id: str) -> str:
    """The displayed numbers (1-based) of the scenes that use a drawing, for the messages."""
    return ", ".join(str(i + 1) for i in report.scenes_of.get(layer_id, [])) or "?"


@dataclass
class LayersReport:
    drawn: list[str] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    #: Drawings refused by the check but kept (id → reasons in French): « Dessins à vérifier » (#275).
    refused: dict[str, list[str]] = field(default_factory=dict)
    #: Drawings that wait for their base drawing (not made because the base call failed): not lost (#257).
    waiting: dict[str, str] = field(default_factory=dict)
    #: Drawings that could not be made (id → error).
    failed: dict[str, str] = field(default_factory=dict)
    unplayable: dict[int, str] = field(default_factory=dict)
    composed: list[int] = field(default_factory=list)
    #: Scenes whose still image was kept (dropped by hand) while their layers were registered (#218).
    kept_stills: list[int] = field(default_factory=list)
    #: Drawings not started because the circuit breaker opened (#216).
    skipped: list[str] = field(default_factory=list)
    #: The circuit breaker opened: ``MAX_FINAL_FAILURES`` calls failed in this run of the command (technical only).
    tripped: bool = False
    #: The drawings to check, for the CLI and the app: id, scenes (1-based), reasons, measures (#275).
    flagged: list[dict[str, Any]] = field(default_factory=list)
    #: Scenes (index, 0-based) of each drawing of this command, to name the scenes to take up again.
    scenes_of: dict[str, list[int]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """What the app shows after the task (#216): counts and the scenes to take up again (numbers shown, 1-based)."""

        def scenes(ids: Iterable[str]) -> list[int]:
            return sorted({i + 1 for each in ids for i in self.scenes_of.get(each, [])})

        return {
            "drawn": len(self.drawn),
            "reused": len(self.reused) + len(self.manual),
            "refused": sorted(self.refused),
            "refused_scenes": scenes(self.refused),
            "flagged": self.flagged,
            "failed": sorted(self.failed),
            "failed_scenes": scenes(self.failed),
            "waiting": sorted(self.waiting),
            "waiting_scenes": scenes(self.waiting),
            "skipped": len(self.skipped),
            "skipped_scenes": scenes(self.skipped),
            "tripped": self.tripped,
        }


def flagged_lines(flagged: list[dict[str, Any]]) -> list[str]:
    """The « Dessins à vérifier » of a command, in French, with what to type for each one (#275)."""
    if not flagged:
        return []
    lines = [f"Dessins à vérifier ({len(flagged)}) :"]
    for item in flagged:
        numbers = ", ".join(str(n) for n in item["scenes"]) or "?"
        plural = "scènes" if len(item["scenes"]) > 1 else "scène"
        lines.append(f"  {item['id']} ({plural} {numbers} : {' ; '.join(item['reasons'])})")
        lines.append(
            f"    gratuit : video-gen layers RUN --keep {item['id']}   |   payant : video-gen layers RUN --redraw "
            f"{item['id']}"
        )
    return lines


def _find_cast(visuals_dir: Path, character_id: str) -> Path | None:
    for suffix in _IMAGE_SUFFIXES:
        candidate = visuals_dir / CAST_DIR / f"{character_id}{suffix}"
        if candidate.exists():
            return candidate
    return None


class LayerGenerator:
    """Make the layer drawings of a run, once, and reuse them from one scene to the next."""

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
        chosen = plan_recipes([scene.staging for scene in script.scenes])
        asked: dict[int, str] = {}
        if visuals_dir is not None:
            for key, choice in load_choices(visuals_dir).scenes.items():
                if choice.recipe:
                    asked[int(key)] = choice.recipe
        asked.update(override or {})
        for i, recipe in asked.items():
            if 0 <= i < len(chosen) and chosen[i] is not None and recipe in RECIPE_LABELS:
                chosen[i] = cast(Recipe, recipe)
        return chosen

    def specs(
        self,
        raw_script: dict[str, Any],
        scenes: set[int] | None = None,
        visuals_dir: Path | None = None,
        override: dict[int, str] | None = None,
    ) -> tuple[list[LayerSpec], list[int], dict[int, str]]:
        """The drawings of the chosen scenes, merged by id, in an order where every reference comes first.

        Returns:
            the specs, the scenes they come from, and the scenes that cannot be drawn with their reason.
        """
        script = load_script(raw_script)
        recipes = self.recipes(script, visuals_dir, override)
        merged: dict[str, LayerSpec] = {}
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
            for spec in found:
                if spec.id in merged:
                    merged[spec.id].scenes |= spec.scenes
                else:
                    merged[spec.id] = spec
        return list(merged.values()), used, unplayable

    @staticmethod
    def _levels(specs: Sequence[LayerSpec]) -> list[list[LayerSpec]]:
        """Group the specs by depth: a drawing waits for the drawings it takes as references."""
        depth: dict[str, int] = {}
        by_id = {s.id: s for s in specs}

        def level(spec: LayerSpec) -> int:
            if spec.id not in depth:
                depth[spec.id] = 1 + max((level(by_id[r]) for r in spec.refs if r in by_id), default=-1)
            return depth[spec.id]

        out: dict[int, list[LayerSpec]] = {}
        for spec in specs:
            out.setdefault(level(spec), []).append(spec)
        return [out[k] for k in sorted(out)]

    def _model_key(self) -> str:
        return f"{self.ai.model}|{self.settings.visuals.image_size}"

    def _key(self, spec: LayerSpec, visuals_dir: Path, layers_dir: Path, index: LayersIndex) -> str | None:
        """The key of a drawing, or None when a reference does not exist yet."""
        shas: list[str] = []
        for character_id in spec.cast:
            ref = _find_cast(visuals_dir, character_id)
            if ref is None:
                return None
            shas.append(sha256(ref))
        for ref_id in spec.refs:
            entry = index.layers.get(ref_id)
            if entry is None or not (layers_dir / entry.file).exists():
                return None
            shas.append(sha256(layers_dir / entry.file))
        return _key(self._model_key(), spec.prompt, *shas)

    def _decide(
        self,
        spec: LayerSpec,
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
        forced: set[str],
        pending: set[str],
    ) -> str:
        """``draw``, ``keep`` or ``manual``."""
        path = layers_dir / spec.file
        entry = index.layers.get(spec.id)
        if spec.id in forced:
            return "draw"
        if entry is not None and entry.origin == "kept" and path.exists() and entry.sha256 == sha256(path):
            return "keep"  # the person kept it (#257): never drawn again by itself, only « Redessiner » replaces it
        if path.exists() and (entry is None or entry.sha256 != sha256(path) or entry.origin == "manual"):
            return "manual"
        if not path.exists() or entry is None:
            return "draw"
        if any(ref in pending for ref in spec.refs):
            return "draw"
        key = self._key(spec, visuals_dir, layers_dir, index)
        if key is None or entry.key != key:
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
        pending: set[str] = set()
        casts = {c for s in specs for c in s.cast}
        # A character whose reference image is missing blocks its drawings; the plan counts them as to draw.
        missing = {c for c in casts if _find_cast(visuals_dir, c) is None}
        for spec in specs:
            decision = (
                "draw"
                if set(spec.cast) & missing
                else self._decide(spec, visuals_dir, layers_dir, index, redraw or set(), pending)
            )
            if decision == "draw":
                plan.new.append(spec.id)
                pending.add(spec.id)
            elif decision == "manual":
                plan.manual.append(spec.id)
            elif decision == "waiting":
                plan.waiting.append(spec.id)
            else:
                plan.reused.append(spec.id)
        if plan.new:
            # A drawing is shared by every scene that names it, also those outside this plan (#272).
            every, _, _ = self.specs(raw_script, None, visuals_dir, override)
            full = {s.id: s for s in every}
            for layer_id in plan.new:
                found = full.get(layer_id)
                if found is not None:
                    plan.used_by[layer_id] = sorted(found.scenes)
                    if found.base:
                        plan.bases[layer_id] = found.base
        return plan

    # ------------------------------------------------------------------ drawing

    def generate(
        self,
        raw_script: dict[str, Any],
        visuals_dir: Path,
        scenes: set[int] | None = None,
        redraw: set[str] | None = None,
    ) -> LayersReport:
        """Make the missing drawings, compute the marks, compose the still image of every scene.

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
        index = self.load_index(visuals_dir)
        report = LayersReport(unplayable=unplayable)
        report.scenes_of = {s.id: sorted(s.scenes) for s in specs}
        by_id = {s.id: s for s in specs}
        forced = redraw or set()
        total = len(self.plan(raw_script, visuals_dir, scenes, redraw).new)  # for « dessin k / N »
        blocked: set[str] = set()
        pending: set[str] = set()
        for level in self._levels(specs):
            jobs: list[LayerSpec] = []
            for spec in level:
                # A base that is « to check » is a drawing like another: only a base that failed holds the pair back.
                blocker = [r for r in spec.refs if r in blocked]
                if blocker:
                    blocked.add(spec.id)
                    report.waiting[spec.id] = f"en attente de son dessin de base ({', '.join(blocker)})"
                    continue
                decision = self._decide(spec, visuals_dir, layers_dir, index, forced, pending)
                if decision == "manual":
                    self._adopt(spec, layers_dir, index)
                    report.manual.append(spec.id)
                elif decision == "draw":
                    jobs.append(spec)
                    pending.add(spec.id)
                else:
                    report.reused.append(spec.id)
                    entry = index.layers.get(spec.id)
                    if entry is not None and entry.refused:
                        report.refused[spec.id] = entry.refusals
            self._run_level(jobs, visuals_dir, layers_dir, index, report, blocked, total)
            self.save_index(visuals_dir, index)
        events.progress("visuals", "Composition…", phase="compose")
        self._marks_pass(by_id, layers_dir, index)
        self._compose_pass(raw_script, used, specs, visuals_dir, layers_dir, index, report)
        self.save_index(visuals_dir, index)
        report.flagged = self._flagged(report, layers_dir, index)
        logger.info(
            f"Calques : {len(report.drawn)} dessinés, {len(report.reused) + len(report.manual)} réutilisés, "
            f"{len(report.refused)} refusés, {len(report.failed)} en échec"
        )
        events.emit("layers_report", **report.summary())
        if report.failed or report.waiting:
            lines = [f"{k} (scène {_numbers(report, k)} : {v})" for k, v in report.failed.items()]
            lines += [f"{k} (scène {_numbers(report, k)} : {v})" for k, v in report.waiting.items()]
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
                f"votre dessin à la place (même nom de fichier, dans {layers_dir})."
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

    def _adopt(self, spec: LayerSpec, layers_dir: Path, index: LayersIndex) -> None:
        """A drawing the user dropped: kept as it is, marked as theirs (its marks are recomputed)."""
        path = layers_dir / spec.file
        previous = index.layers.get(spec.id)
        index.layers[spec.id] = LayerEntry(
            key="",
            kind=spec.kind,
            file=spec.file,
            origin="manual",
            sha256=sha256(path),
            prompt=spec.prompt,
            scenes=sorted(spec.scenes),
            marks_key=previous.marks_key if previous and previous.sha256 == sha256(path) else None,
        )

    def _run_level(
        self,
        jobs: list[LayerSpec],
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
        report: LayersReport,
        blocked: set[str],
        total: int,
    ) -> None:
        if not jobs:
            return

        def run(spec: LayerSpec) -> None:
            with self._lock:
                if report.tripped:
                    # The breaker is open: this drawing is not started (calls already under way finish).
                    report.skipped.append(spec.id)
                    blocked.add(spec.id)
                    events.scene("visuals", spec.id, "failed", error="arrêt anticipé (disjoncteur)")
                    return
            events.scene("visuals", spec.id, "started")
            try:
                entry = self._draw(spec, visuals_dir, layers_dir, index)
            except Exception as e:
                logger.error(f"{spec.id} : génération en échec ({e})")
                events.scene("visuals", spec.id, "failed", error=str(e))
                with self._lock:
                    report.failed[spec.id] = str(e)
                    blocked.add(spec.id)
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

    def _draw(self, spec: LayerSpec, visuals_dir: Path, layers_dir: Path, index: LayersIndex) -> LayerEntry:
        """One drawing: one call, one check. A refused drawing is kept in place with its reasons (#275)."""
        references: list[Path] = []
        for character_id in spec.cast:
            ref = _find_cast(visuals_dir, character_id)
            if ref is None:
                raise ValueError(f"image de référence manquante : {character_id} (dessinez d'abord les personnages)")
            references.append(ref)
        for ref_id in spec.refs:
            references.append(layers_dir / index.layers[ref_id].file)
        key = self._key(spec, visuals_dir, layers_dir, index)
        assert key is not None
        base_img = load_bgr(layers_dir / index.layers[spec.base].file) if spec.base else None
        target = layers_dir / spec.file
        tmp = target.with_name(f"{target.stem}.new.png")
        first_scene = min(spec.scenes) if spec.scenes else None
        with costs.scene(first_scene):
            self.ai.generate(spec.prompt, tmp, references)
        img = load_bgr(tmp)
        inspected = self._inspect(spec, img, base_img)
        self._journal(layers_dir, spec, 1, inspected)
        hard = [r for r in inspected.refusals if not r.soft]
        if hard:
            reasons = "; ".join(r.french for r in hard)
            logger.warning(f"{spec.id} : refusé par le contrôle ({reasons}), gardé à vérifier")
        history.archive(visuals_dir, target.with_suffix(""))  # the drawing it replaces is kept (#238)
        os.replace(tmp, target)
        return LayerEntry(
            key=key,
            kind=spec.kind,
            file=spec.file,
            sha256=sha256(target),
            prompt=spec.prompt,
            refusals=[r.french for r in hard],
            scenes=sorted(spec.scenes),
        )

    @staticmethod
    def _inspect(spec: LayerSpec, img: Any, base_img: Any) -> Inspection:
        """The check of one try: on its own, then against the base drawing of a pair."""
        alone = inspect_layer(spec.kind, img)
        if base_img is None:
            return alone
        pair = inspect_pair(spec.kind, base_img, img)
        return Inspection([*alone.refusals, *pair.refusals], {**alone.measures, **pair.measures})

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
        shown. It unblocks the drawings that wait for it (a pair, a decor with an object) and is never drawn again
        by ``generate``; only an explicit redraw replaces it (the old file goes to the history).

        Raises:
            ValueError: in French, when the drawing is unknown, has no file, or is not refused.
        """
        specs, used, _ = self.specs(raw_script, None, visuals_dir)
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
            entry.sha256 = sha256(path)
            self.save_index(visuals_dir, index)
        warnings: list[str] = []
        self._marks_pass(by_id, layers_dir, index)
        found = load_marks(layers_dir, entry)
        if found is None and self._mark_inputs(by_id[layer_id], by_id, layers_dir, index) is not None:
            warnings.append(
                "Les repères de ce dessin n'ont pas pu être calculés : placez-les à la main dans le panneau."
            )
        if found is not None and found.flags.get("paper_cutout"):
            warnings.append("Les jambes ne sont pas séparées : le personnage sera animé en papier découpé.")
        self.save_index(visuals_dir, index)
        mine = [i for i in used if i in entry.scenes]
        if mine:
            self._compose_pass(raw_script, mine, specs, visuals_dir, layers_dir, index, LayersReport())
            self.save_index(visuals_dir, index)
        return KeepResult(layer=layer_id, warnings=warnings)

    def recheck(self, raw_script: dict[str, Any], visuals_dir: Path) -> RecheckResult:
        """Check the refused drawings again with the current rules, on the files already there (free, no call).

        A drawing that passes now becomes accepted; the others keep their refusal with the new reasons and
        measures. Drawings dropped (``manual``) or kept by the person are never touched.
        """
        specs, used, _ = self.specs(raw_script, None, visuals_dir)
        by_id = {s.id: s for s in specs}
        layers_dir = visuals_dir / LAYERS_DIR
        index = self.load_index(visuals_dir)
        result = RecheckResult()
        for spec in specs:
            entry = index.layers.get(spec.id)
            if entry is None or entry.origin != "generated" or not entry.refused:
                continue
            path = layers_dir / entry.file
            base_entry = index.layers.get(spec.base) if spec.base else None
            try:
                img = load_bgr(path)
                base_img = load_bgr(layers_dir / base_entry.file) if base_entry else None
                inspected = self._inspect(spec, img, base_img)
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
            touched = [i for i in used if any(i in index.layers[a].scenes for a in result.accepted)]
            self._compose_pass(raw_script, touched, specs, visuals_dir, layers_dir, index, LayersReport())
            self.save_index(visuals_dir, index)
        return result

    # ------------------------------------------------------------------ marks

    def _marks_pass(self, specs: dict[str, LayerSpec], layers_dir: Path, index: LayersIndex) -> None:
        """Compute the marks of every accepted drawing whose inputs changed. A clicked mark is kept."""
        for spec in specs.values():
            entry = index.layers.get(spec.id)
            if entry is None or not (layers_dir / entry.file).exists():
                continue
            inputs = self._mark_inputs(spec, specs, layers_dir, index)
            if inputs is None:
                continue
            key = _key(*(sha256(p) for p in inputs))
            if entry.marks_key == key and marks_path(layers_dir, entry).exists():
                continue
            try:
                fresh = self._compute_marks(spec, specs, layers_dir, index)
            except Exception as e:  # a drawing the analysis cannot read must not stop the others
                logger.warning(f"{spec.id} : repères non calculés ({e})")
                continue
            if fresh is None:
                continue
            fresh = marks_mod.merge(fresh, load_marks(layers_dir, entry))
            _write_atomic(marks_path(layers_dir, entry), fresh.model_dump_json(indent=2))
            entry.marks_key = key

    @staticmethod
    def _mark_inputs(
        spec: LayerSpec, specs: dict[str, LayerSpec], layers_dir: Path, index: LayersIndex
    ) -> list[Path] | None:
        """The drawings the marks of ``spec`` are computed from, or None when it has no marks or one is missing."""
        own = layers_dir / spec.file
        if spec.kind in ("walker", "profile", "standing", "crowd"):
            return [own]
        if spec.kind == "face":
            partner = f"{spec.id}:closed"
            files = [own, *([layers_dir / index.layers[partner].file] if partner in index.layers else [])]
            return files if len(files) == 2 and files[1].exists() else None
        return None

    @staticmethod
    def _compute_marks(
        spec: LayerSpec, specs: dict[str, LayerSpec], layers_dir: Path, index: LayersIndex
    ) -> Marks | None:
        own = load_bgr(layers_dir / spec.file)
        if spec.kind == "walker":
            return marks_mod.walker_marks(matte_of(own))
        if spec.kind in ("profile", "standing", "crowd"):
            layer = matte_of(own)
            if spec.animal:
                return marks_mod.animal_marks(layer, profile=spec.kind == "profile")
            return marks_mod.standing_marks(layer)
        if spec.kind == "face":
            return marks_mod.face_marks(own, load_bgr(layers_dir / index.layers[f"{spec.id}:closed"].file), spec.animal)
        return None

    # ------------------------------------------------------------------ still image of the scene

    def _compose_pass(
        self,
        raw_script: dict[str, Any],
        used: list[int],
        specs: list[LayerSpec],
        visuals_dir: Path,
        layers_dir: Path,
        index: LayersIndex,
        report: LayersReport,
    ) -> None:
        """Compose, for free, the image of every scene whose drawings are all made (« to check » ones included)."""
        script = load_script(raw_script)
        recipes = self.recipes(script, visuals_dir)
        visuals = KeyframeGenerator.load_index(visuals_dir)
        label = self.settings.visuals.label
        for i in used:
            scene_specs_ = [s for s in specs if i in s.scenes]
            entries = [index.layers.get(s.id) for s in scene_specs_]
            if any(e is None for e in entries):
                continue
            recipe, scene = recipes[i], script.scenes[i]
            assert recipe is not None and scene.staging is not None
            files = [layers_dir / e.file for e in entries if e is not None]
            key = _key(recipe, scene.staging.framing, label, *(sha256(f) for f in files))
            existing = next(
                (
                    visuals_dir / f"scene_{i:02d}{s}"
                    for s in _IMAGE_SUFFIXES
                    if (visuals_dir / f"scene_{i:02d}{s}").exists()
                ),
                None,
            )
            previous = visuals.scenes.get(str(i))
            layer_ids = [s.id for s in scene_specs_]
            # The scene is playable as soon as its drawings are accepted, whatever the state of its still image
            # (#218): a still dropped by hand only keeps the still, it never keeps the scene from moving.
            reason = self._still_kept_reason(existing, previous, key)
            if reason == "unchanged":
                index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids, composed_key=key)
                continue
            if reason is not None:
                if str(i) not in index.scenes:  # said once, not at every run
                    logger.info(f"scène {i + 1} : image fixe conservée ({reason}) ; animée avec ses calques")
                    report.kept_stills.append(i)
                index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids)
                continue
            drawings = self._roles(scene_specs_, layers_dir, index)
            frame = compose_still(recipe, scene.staging.framing, drawings, counts=(CROWD_FAR, CROWD_NEAR))
            target = visuals_dir / f"scene_{i:02d}.png"
            if previous is not None and previous.kind != COMPOSED:
                history.archive(visuals_dir, target.with_suffix(""), previous)  # a paid or dropped still is kept (#238)
            for suffix in _IMAGE_SUFFIXES:
                target.with_suffix(suffix).unlink(missing_ok=True)
            save_png(target, frame)
            if label:
                labelled = target.with_name(target.stem + ".labelled.png")
                add_label(target, labelled, label, resource_path(self.settings.captions.fonts_dir))
                os.replace(labelled, target)
            visuals.scenes[str(i)] = ImageEntry(
                key=key, file=target.name, kind=COMPOSED, sha256=sha256(target), prompt=""
            )
            index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids, composed_key=key)
            report.composed.append(i)
        KeyframeGenerator.save_index(visuals_dir, visuals)

    REPLACED_DIR = "_remplacées"

    def use_composed(self, raw_script: dict[str, Any], visuals_dir: Path, scene: int) -> list[str]:
        """Replace the still image of a scene with the one composed from its drawings (#218).

        The user's image is moved to ``visuals/_remplacées/`` (never deleted); the composed image is recorded as
        ``COMPOSED``. Free. Returns the moved files (names only).

        Raises:
            ValueError: in French, when the drawings of the scene are not all accepted.
        """
        specs, used, _ = self.specs(raw_script, {scene}, visuals_dir)
        index = self.load_index(visuals_dir)
        layers_dir = visuals_dir / LAYERS_DIR
        mine = [s for s in specs if scene in s.scenes]
        entries = [index.layers.get(s.id) for s in mine]
        if scene not in used or not mine or any(e is None or not (layers_dir / e.file).exists() for e in entries):
            raise ValueError(
                f"Scène {scene + 1} : tous les calques ne sont pas dessinés, l'image composée n'existe pas."
            )
        moved: list[str] = []
        spare = visuals_dir / self.REPLACED_DIR
        for suffix in _IMAGE_SUFFIXES:
            old = visuals_dir / f"scene_{scene:02d}{suffix}"
            if not old.exists():
                continue
            spare.mkdir(exist_ok=True)
            target = spare / old.name
            n = 1
            while target.exists():
                n += 1
                target = spare / f"{old.stem}.{n}{old.suffix}"
            os.replace(old, target)
            moved.append(target.name)
            history.record(
                visuals_dir,
                old.with_suffix(""),
                target,
                KeyframeGenerator.load_index(visuals_dir).scenes.get(str(scene)),
            )
        shown = KeyframeGenerator.load_index(visuals_dir)
        shown.scenes.pop(str(scene), None)
        KeyframeGenerator.save_index(visuals_dir, shown)
        self._compose_pass(raw_script, [scene], specs, visuals_dir, layers_dir, index, LayersReport())
        self.save_index(visuals_dir, index)
        return moved

    def still_kept(self, visuals_dir: Path, scene: int) -> str | None:
        """Why the still image of a scene is not the composed one (None when it is, or when there is none)."""
        existing = next(
            (
                visuals_dir / f"scene_{scene:02d}{s}"
                for s in _IMAGE_SUFFIXES
                if (visuals_dir / f"scene_{scene:02d}{s}").exists()
            ),
            None,
        )
        if existing is None:
            return None
        previous = KeyframeGenerator.load_index(visuals_dir).scenes.get(str(scene))
        reason = self._still_kept_reason(existing, previous, "")
        return reason if reason not in (None, "unchanged") else None

    @staticmethod
    def _still_kept_reason(existing: Path | None, previous: ImageEntry | None, key: str) -> str | None:
        """Why the still image of a scene is kept as it is: None = compose it, ``"unchanged"`` = already composed.

        Only an image this program made (``GENERATED`` or ``COMPOSED`` with the hash it recorded) is replaced; any
        other file is the user's and wins (CLAUDE.md, « les fichiers édités à la main gagnent »).
        """
        if existing is None:
            return None
        if previous is None:
            return "image déposée à la main : aucune entrée dans l'index des images"
        if sha256(existing) != previous.sha256:
            return "image déposée à la main : le fichier a changé depuis son enregistrement"
        if previous.kind == MANUAL:
            return "image déposée à la main : marquée comme telle dans l'index des images"
        if previous.kind == COMPOSED and previous.key == key:
            return "unchanged"
        return None

    @staticmethod
    def _roles(specs: list[LayerSpec], layers_dir: Path, index: LayersIndex) -> dict[str, Any]:
        """The drawings of a scene by role, for ``compose_still``."""
        out: dict[str, Any] = {}
        for spec in specs:
            path = layers_dir / index.layers[spec.id].file
            if spec.kind == "crowd":
                out["crowd_far" if spec.id.endswith(":far") else "crowd_near"] = load_bgr(path)
            elif spec.kind == "decor":
                out["decor"] = load_bgr(path)
            elif spec.kind in ("walker", "profile", "standing", "face"):
                out.setdefault(spec.kind, load_bgr(path))
        return out

    # ------------------------------------------------------------------ files

    @staticmethod
    def load_index(visuals_dir: Path) -> LayersIndex:
        path = visuals_dir / LAYERS_DIR / INDEX
        if not path.exists():
            return LayersIndex()
        return LayersIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))

    @staticmethod
    def save_index(visuals_dir: Path, index: LayersIndex) -> None:
        _write_atomic(visuals_dir / LAYERS_DIR / INDEX, index.model_dump_json(indent=2))
