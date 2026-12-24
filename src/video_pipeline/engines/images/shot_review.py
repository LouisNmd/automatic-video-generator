"""Reading again the images of a written video (#434): weak shots get a new plan, which the person accepts or not.

One Claude call for the whole video, a second one only for the proposals that break a rule. Nothing is applied and
nothing is drawn here: ``shot_review.json`` holds the proposals, beside the run and in no fingerprint. Each one keeps
the fingerprint of the text and plan it starts from, so that it is refused once they changed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core import run_state as rs
from ...core.config import Settings
from ...core.files import read_model, write_json_atomic
from ...core.hashing import sha256_file, sha256_json
from ...core.prompt_files import load_system_prompt
from ...core.rhythm import PEAK_BEATS
from ...core.run_files import scene_image
from ...core.scene2d_choices import load_choices
from ...core.script_models import Script, Shot, Staging
from ...core.script_rules import motion_problems, staging_problems
from ...core.staging import RECIPE_LABELS, candidates
from .archive import records
from .image_texts import dropped, recipe_of
from .visuals import KeyframeGenerator

__all__ = ["REVIEW_FILE", "SceneReview", "ShotReview", "ShotReviewer", "exclusions", "plan_fingerprint"]

REVIEW_FILE = "shot_review.json"

#: Words of a frame that ask the image model to write something readable.
_TEXT_ASKED = re.compile(
    r"\b(?:sign|banner|poster|paper|board|page|label)s?\s+(?:reading|saying)\b|\bthat (?:reads|says)\b"
    r"|\bwith the words?\b|\bwritten\b|\bheadline\b|\bcaption\b|[\"“«][^\"”»]{2,}[\"”»]",
    re.I,
)


class _Verdict(BaseModel):
    index: int = Field(description="Numéro de la scène, à partir de 0.")
    idea: str = Field(description="L'idée de la phrase, en quelques mots, en français.")
    verdict: Literal["forte", "faible"]
    reason: str = Field(description="Pourquoi, en une phrase, en français.")
    before_fr: str = Field(description="Image faible : l'image actuelle décrite en français. Sinon vide.")
    after_fr: str = Field(description="Image faible : la nouvelle image décrite en français. Sinon vide.")
    shot: Shot | None = Field(description="Image faible : le nouveau plan. Sinon null.")
    staging: Staging | None = Field(description="Image faible : la nouvelle mise en scène. Sinon null.")


class _Answer(BaseModel):
    scenes: list[_Verdict] = Field(description="Une entrée par scène demandée.")


class SceneReview(BaseModel):
    index: int
    idea: str = ""
    strong: bool = True
    reason: str = ""
    before_fr: str = ""
    after_fr: str = ""
    #: The proposed plan; None for a strong image, an excluded scene or a refused proposal.
    shot: dict[str, Any] | None = None
    staging: dict[str, Any] | None = None
    #: Why the proposal of a weak image was not kept (French).
    refused: str = ""
    #: :func:`plan_fingerprint` of the scene the proposal starts from.
    fingerprint: str = ""
    status: Literal["pending", "accepted", "kept"] = "pending"
    #: Once accepted: the plan before (to go back) and the fingerprint of the scene as accepted.
    previous: dict[str, Any] | None = None
    applied: str = ""


class ShotReview(BaseModel):
    scenes: list[SceneReview] = Field(default_factory=list)

    @staticmethod
    def load(run_dir: Path) -> ShotReview:
        return read_model(run_dir / REVIEW_FILE, ShotReview) or ShotReview()

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / REVIEW_FILE, self.model_dump(mode="json"))

    def of(self, index: int) -> SceneReview | None:
        return next((s for s in self.scenes if s.index == index), None)


def plan_fingerprint(script: Script, index: int) -> str:
    """Of what a proposal starts from: the text, the shot and the staging of the scene."""
    scene = script.scenes[index]
    staging = None if scene.staging is None else scene.staging.model_dump(mode="json")
    parts = [scene.text, scene.shot.model_dump(mode="json"), staging]
    return sha256_json(parts, ensure_ascii=False, sort_keys=True, default=None)[:16]


def exclusions(run_dir: Path, script: Script) -> dict[int, str]:
    """The scenes whose picture the person owns or paid to animate: no new plan is proposed for them."""
    visuals = run_dir / rs.VISUALS_DIR
    archives = records.active(run_dir)
    drawn = KeyframeGenerator.load_index(visuals).scenes
    found: dict[int, str] = {}
    for i, scene in enumerate(script.scenes):
        recipe = recipe_of(visuals, script, i)
        still = scene_image(visuals, i) if recipe is None else None
        entry = drawn.get(str(i))
        if i in archives:
            found[i] = "image d'archive"
        elif (scene.image_prompt or "").strip():
            found[i] = "prompt de l'image écrit à la main"
        elif (run_dir / rs.CLIPS_DIR / f"scene_{i:02d}.mp4").exists():
            found[i] = "clip IA déjà fait"
        elif dropped(visuals, script, i, recipe) or (
            still is not None and (entry is None or entry.kind == "manual" or entry.sha256 != sha256_file(still))
        ):
            found[i] = "image déposée par vous"
    return found


def proposal_problems(script: Script, index: int, shot: Shot, staging: Staging | None, chosen: str | None) -> list[str]:
    """What can be checked without the network. ``chosen`` is the 2D plan picked by hand for the scene, if any."""
    scene = script.scenes[index].model_copy(update={"shot": shot, "staging": staging})
    problems = [] if shot.frame.strip() else ["image de départ vide"]
    unknown = sorted(set(shot.characters) - {member.id for member in script.cast})
    if unknown:
        problems.append(f"personnages inconnus : {', '.join(unknown)}")
    problems += [p.split(" : ", 1)[-1] for p in motion_problems(index, scene, script)]
    if script.scenes[index].staging is not None:
        problems += [p.split(" : ", 1)[-1] for p in staging_problems(index, scene)]
        if staging is not None and staging.subject == "object" and shot.characters:
            problems.append("un plan d'objet ne montre aucun personnage")
    if shot.camera == "crash_zoom" and scene.beat not in PEAK_BEATS:
        problems.append("crash_zoom est réservé à l'accroche et au retournement")
    if _TEXT_ASKED.search(shot.frame):
        problems.append("l'image demande un texte lisible")
    if chosen and staging is not None and chosen not in candidates(staging):
        problems.append(f"ne convient pas au plan « {RECIPE_LABELS.get(chosen, chosen)} » choisi à la main")
    return problems


class ShotReviewer:
    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def review(self, run_dir: Path, script: Script, held: dict[int, str] | None = None) -> ShotReview:
        """Read every image, save and return the proposals. The script is never touched.

        Raises:
            RuntimeError: with a French message when Claude gave nothing usable. Nothing is saved.
        """
        excluded = (held or {}) | exclusions(run_dir, script)
        hand = {int(k): c.recipe for k, c in load_choices(run_dir / rs.VISUALS_DIR).scenes.items() if c.recipe}
        system = load_system_prompt("shot_review_system.txt")
        wanted = list(range(len(script.scenes)))
        user = _user_prompt(run_dir, script, excluded)
        found = self._ask(system, user, script, len(wanted))
        if not found:
            raise RuntimeError("La relecture n'a rendu aucune scène. Rien n'a été enregistré : relancez.")
        records_ = {i: _record(script, i, v, excluded, hand.get(i)) for i, v in found.items()}
        again = [i for i, record in records_.items() if record.refused]
        if again:
            listed = "\n".join(f"- scène {i} : {records_[i].refused}" for i in again)
            retry = f"{user}\n\nTes plans des scènes suivantes ne respectaient pas les règles :\n{listed}\n"
            retry += f"Rends seulement les scènes {', '.join(map(str, again))}."
            try:
                second = self._ask(system, retry, script, len(again))
            except Exception as e:  # the first answer is paid for: it is kept
                logger.warning(f"Relecture des images : second essai impossible ({e})")
                second = {}
            for i in again:
                if i in second and second[i].verdict == "faible":
                    records_[i] = _record(script, i, second[i], excluded, hand.get(i))
        previous = ShotReview.load(run_dir)
        for i, record in list(records_.items()):
            old = previous.of(i)
            # An accepted plan found strong keeps its way back.
            if record.strong and old and old.status == "accepted" and old.applied == record.fingerprint:
                records_[i] = old
        result = ShotReview(scenes=[records_[i] for i in sorted(records_)])
        result.save(run_dir)
        return result

    def _ask(self, system: str, user: str, script: Script, scenes: int) -> dict[int, _Verdict]:
        # Room for every scene to be weak, plus what the model thinks: a cut answer would lose a paid call.
        budget = max(self.settings.llm.max_tokens, 6_000 + 900 * scenes)
        answer = self.llm.parse(system, user, _Answer, max_tokens=budget)
        return {v.index: v for v in answer.scenes if 0 <= v.index < len(script.scenes)}


def _record(script: Script, index: int, found: _Verdict, excluded: dict[int, str], chosen: str | None) -> SceneReview:
    record = SceneReview(
        index=index,
        idea=found.idea,
        strong=found.verdict == "forte",
        reason=found.reason,
        fingerprint=plan_fingerprint(script, index),
    )
    if record.strong or index in excluded:
        return record
    record.before_fr, record.after_fr = found.before_fr, found.after_fr
    original = script.scenes[index]
    # A scene without a staging is a still image: a proposal must not turn it into a 2D scene.
    staging = None if original.staging is None else found.staging
    if found.shot is None:
        record.refused = "aucun nouveau plan proposé"
        return record
    problems = proposal_problems(script, index, found.shot, staging, chosen)
    if problems:
        record.refused = " ; ".join(problems)
        return record
    record.shot = found.shot.model_dump(mode="json", exclude_none=True)
    if staging is not None:
        record.staging = staging.model_dump(mode="json", exclude_defaults=True)
    return record


def _verdicts(run_dir: Path) -> dict[int, list[str]]:
    """The checked claims of each scene with their verdict, from ``factcheck.json``."""
    try:
        checks = json.loads((run_dir / "factcheck.json").read_text(encoding="utf-8"))["checks"]
        found: dict[int, list[str]] = {}
        for check in checks:
            found.setdefault(int(check["scene"]), []).append(f"{check['claim']} ({check['verdict']})")
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return found


def _user_prompt(run_dir: Path, script: Script, excluded: dict[int, str]) -> str:
    cast = "\n".join(f"- {c.id} ({c.name}) : {c.look}" for c in script.cast)
    claims = _verdicts(run_dir)
    lines = [f"Époque et lieu : {script.setting}", f"Distribution :\n{cast}"]
    for i, scene in enumerate(script.scenes):
        shot = scene.shot
        lines += [
            f"\nScène {i} (beat {scene.beat}) :",
            f"  phrase dite : {scene.text}",
            f"  frame : {scene.image_prompt or shot.frame}",
            f"  motion : {shot.motion}",
            f"  personnages : {', '.join(shot.characters) or 'aucun'}",
            f"  caméra : {shot.camera} ; lumière : {shot.light}",
        ]
        if scene.staging is not None:
            s = scene.staging
            lines.append(
                f"  staging : subject {s.subject}, action {s.action}, framing {s.framing}, decor « {s.decor} »"
                + (f", object « {s.object} »" if s.object else "")
            )
        if claims.get(i):
            lines.append(f"  affirmations vérifiées : {' ; '.join(claims[i])}")
        if i in excluded:
            lines.append(f"  à ne pas changer ({excluded[i]})")
    return "\n".join(lines)
