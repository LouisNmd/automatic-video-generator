"""The image of the first scene, written by its own call just before it is drawn (#467).

The hook engine writes its plans along with twelve sentences and judges the sentence: nothing judged the picture for
itself. Here one call, with a prompt that speaks of this image only, imagines three and keeps the most intriguing.
``first_image.json`` keeps what was written, beside the run and in no fingerprint: a redraw with the same sentence
reuses it instead of asking again.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core.config import Settings
from ...core.files import read_model, write_json_atomic
from ...core.hashing import sha256_text
from ...core.prompt_files import load_system_prompt
from ...core.script_models import Script, Shot, Staging
from .shot_review import proposal_problems

__all__ = ["FILE", "FirstImage", "FirstImageError", "FirstImageWriter", "Written", "sentence_hash"]

FILE = "first_image.json"
PROMPT = "first_image_system.txt"


class FirstImageError(RuntimeError):
    """No usable plan came back; the message is in French."""


class Idea(BaseModel):
    sentence: str = Field(description="L'image, en une phrase, en français.")
    means: str = Field(description="Le moyen fort utilisé, en quelques mots.")


class _Answer(BaseModel):
    ideas: list[Idea] = Field(description="Trois images, avec trois moyens différents.")
    kept: int = Field(description="Numéro de l'idée gardée, à partir de 1.")
    why: str = Field(description="Pourquoi elle intrigue le plus, en français.")
    description_fr: str = Field(description="L'image gardée, décrite en français.")
    shot: Shot
    staging: Staging


class Written(BaseModel):
    ideas: list[Idea] = Field(default_factory=list)
    why: str = ""
    description_fr: str = ""
    shot: dict[str, Any]
    staging: dict[str, Any] | None = None


class FirstImage(BaseModel):
    """``first_image.json``."""

    state: Literal["written"] = "written"
    #: :func:`sentence_hash` of the text of scene 1 the plan was written for.
    sentence: str
    #: ``shot_review.plan_fingerprint`` of scene 1 with the plan written.
    fingerprint: str
    written: Written

    @staticmethod
    def load(run_dir: Path) -> FirstImage | None:
        return read_model(run_dir / FILE, FirstImage)

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / FILE, self.model_dump(mode="json"))


def sentence_hash(text: str) -> str:
    return sha256_text(" ".join(text.split()))[:16]


class FirstImageWriter:
    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def write(self, script: Script, verdicts: list[str], chosen: str | None, zone: str) -> Written:
        """Ask for the plan of scene 1; one more try when it breaks a rule. Nothing is saved here.

        Args:
            verdicts: the checked claims of the video, with their verdict.
            chosen: the 2D plan picked by hand for the scene, which the new staging must fit.
            zone: where the sentence is written on the screen (French), for rule 7.

        Raises:
            FirstImageError: with a French message.
        """
        system = load_system_prompt(PROMPT)
        user = self._user(script, verdicts, chosen, zone)
        current = script.scenes[0].staging
        problems: list[str] = []
        for attempt in range(2):
            asked = user
            if attempt:
                asked += "\n\nTon plan ne respectait pas les règles : " + " ; ".join(problems) + ". Corrige-le."
            answer = self.llm.parse(system, asked, _Answer)
            # A scene without a staging is a still image: it must not turn into a 2D scene.
            staging = None if current is None else answer.staging
            problems = proposal_problems(script, 0, answer.shot, staging, chosen)
            if not problems:
                return Written(
                    ideas=answer.ideas[:3],
                    why=answer.why,
                    description_fr=answer.description_fr,
                    shot=answer.shot.model_dump(mode="json", exclude_none=True),
                    staging=None if staging is None else staging.model_dump(mode="json", exclude_defaults=True),
                )
        raise FirstImageError("plan refusé : " + " ; ".join(problems))

    def _user(self, script: Script, verdicts: list[str], chosen: str | None, zone: str) -> str:
        scene = script.scenes[0]
        lines = [
            f"Phrase d'accroche : {scene.text}",
            "Récit complet, pour savoir ce qu'il ne faut pas dévoiler :",
            *(f"- {s.text}" for s in script.scenes),
            f"Époque et lieu : {script.setting}",
            "Distribution :",
            *(f"- {c.id} ({c.name}) : {c.look}" for c in script.cast),
            "Plan actuel :",
            f"- frame : {scene.shot.frame}",
            f"- motion : {scene.shot.motion}",
            f"- personnages : {', '.join(scene.shot.characters) or 'aucun'}",
        ]
        if scene.staging is not None:
            lines.append(f"- staging : {scene.staging.model_dump_json(exclude_defaults=True)}")
        if verdicts:
            lines += ["Affirmations vérifiées :", *(f"- {v}" for v in verdicts)]
        lines.append(zone)
        if chosen:
            lines.append(f"Le type de plan « {chosen} » a été choisi à la main : ton staging doit lui convenir.")
        return "\n".join(lines)
