"""Writes the motion of scenes that have none: scripts of the previous format, or scenes whose motion was emptied.

One Claude call writes every asked scene at once. Each answer is checked with the rules of
:func:`~video_pipeline.core.script_models.motion_problems`; the scenes that break a rule are asked again, with
the problems. Nothing is saved here: the caller writes the script only when every asked scene passes.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

from .core.config import Settings, resource_path
from .core.script_models import Script, motion_problems
from .llm import LLMClient

#: Longest free instruction the person may give for a rewrite (the app and the CLI refuse more).
MAX_HINT_CHARS = 300


class SceneMotion(BaseModel):
    index: int = Field(description="Numéro de la scène demandée, à partir de 0.")
    motion: str = Field(
        description=(
            "En anglais : ce qui se passe pendant la scène, à partir de l'image de départ, jusqu'à une pose finale. "
            "Une action principale, de 8 à 40 mots. Aucune parole."
        )
    )


class MotionBatch(BaseModel):
    scenes: list[SceneMotion] = Field(description="Une entrée par scène demandée.")


class MotionWriter:
    """Writes ``shot.motion`` for some scenes of a script (Claude)."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 3) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts

    def write(self, script: Script, indexes: list[int], hint: str | None = None) -> dict[int, str]:
        """Return the motion of each scene in ``indexes``, every one of them passing the rules.

        ``hint`` is a free instruction from the person (for instance « plus de mouvement de la foule »).

        Raises:
            RuntimeError: with a French message when a scene still breaks a rule after every attempt.
        """
        system = resource_path("prompts/motion_system.txt").read_text(encoding="utf-8")
        todo = sorted(set(indexes))
        answers: dict[int, str] = {}
        problems: dict[int, list[str]] = {}
        for attempt in range(1, self.attempts + 1):
            batch = self.llm.parse(system, _user_prompt(script, todo, problems, hint), MotionBatch)
            proposed = {item.index: item.motion.strip() for item in batch.scenes if item.index in todo}
            problems = {}
            for i in todo:
                found = _problems_of(script, i, proposed.get(i, ""))
                if found:
                    problems[i] = found
                else:
                    answers[i] = proposed[i]
            if not problems:
                return answers
            logger.warning(f"Mouvement refusé (essai {attempt}/{self.attempts}) : {problems}")
            todo = sorted(problems)
        failing = ", ".join(str(i) for i in todo)
        raise RuntimeError(
            f"Mouvement impossible à écrire pour les scènes {failing} après {self.attempts} essais. "
            "Rien n'a été écrit : relancez la commande, ou écrivez ce mouvement à la main dans l'éditeur."
        )


def apply_motions(raw: dict[str, Any], motions: dict[int, str]) -> dict[str, Any]:
    """The script with the motions written into its scenes; an ``action`` becomes the ``frame``."""
    for i, text in motions.items():
        shot = raw["scenes"][i].setdefault("shot", {})
        if "frame" not in shot and "action" in shot:
            shot["frame"] = shot.pop("action")
        shot["motion"] = text
    return raw


def write_json_atomic(path: Path, data: dict[str, Any] | list[Any]) -> None:
    """A temporary file, then a rename: a crash never leaves a half-written script."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".script.json.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _problems_of(script: Script, index: int, text: str) -> list[str]:
    scene = script.scenes[index]
    candidate = scene.model_copy(update={"shot": scene.shot.model_copy(update={"motion": text})})
    return motion_problems(index, candidate, script)


def _user_prompt(script: Script, indexes: list[int], problems: dict[int, list[str]], hint: str | None) -> str:
    cast = "\n".join(f"- {c.id} ({c.name}) : {c.look}" for c in script.cast)
    lines = [f"Époque et lieu : {script.setting}", f"Personnages :\n{cast}"]
    if hint:
        lines.append(f"Consigne de la personne qui relit (à suivre pour ces scènes, sans la recopier) : {hint}")
    lines += ["", "Scènes à écrire :"]
    for i in indexes:
        scene = script.scenes[i]
        lines += [
            f"\nScène {i} (beat {scene.beat}) :",
            f"  voix-off : {scene.text}",
            f"  image de départ (frame) : {scene.shot.frame}",
            f"  personnages : {', '.join(scene.shot.characters) or 'aucun'}",
            f"  caméra : {scene.shot.camera} ; lumière : {scene.shot.light}",
        ]
        if i in problems:
            lines.append("  ta version précédente ne respectait pas : " + " ; ".join(problems[i]))
    return "\n".join(lines)
