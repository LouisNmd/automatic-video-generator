"""Rewrites or translates the texts of one scene's drawing (#391). Nothing is applied: the person accepts it.

The texts go to Gemini in English; the person reads and asks in French. Every answer carries both.
"""

from __future__ import annotations

import re
from pathlib import Path

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core.config import Settings, resource_path
from ...core.script_models import Script
from .image_texts import Drawing, ImageText, Proposal, ProposedText, french_of, keep_french
from .visuals.prompts import scene_cast

#: Longest instruction.
MAX_INSTRUCTIONS = 1000

_TRANSLATE = (
    "You translate texts that describe a picture, between English and French. Keep every detail, add none, and keep "
    "the proper names. Answer with the same field identifiers."
)


class _Rewritten(BaseModel):
    id: str = Field(description="Identifiant du champ, recopié.")
    english: str = Field(description="Le nouveau texte anglais, envoyé à Gemini.")
    french: str = Field(description="Sa traduction française.")
    old_french: str = Field(description="La traduction française de l'ancien texte.")


class _Answer(BaseModel):
    fields: list[_Rewritten]
    impossible: str = Field(
        default="", description="Vide, sauf si la consigne est impossible pour ce plan : une phrase en français."
    )


class _Text(BaseModel):
    id: str
    text: str


class _Texts(BaseModel):
    fields: list[_Text]


class ImageRewriter:
    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 2) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts

    def rewrite(self, run_dir: Path, script: Script, index: int, plan: Drawing, instructions: str) -> Proposal:
        """The texts of scene ``index`` rewritten as ``instructions`` (French) asks.

        Raises:
            RuntimeError: with a French message when the request cannot be met. Nothing is saved.
        """
        instructions = instructions.strip()
        if not instructions:
            raise ValueError("Écrivez une consigne de réécriture.")
        if len(instructions) > MAX_INSTRUCTIONS:
            raise ValueError(f"La consigne fait plus de {MAX_INSTRUCTIONS} caractères : raccourcissez-la.")
        system = resource_path("prompts/image_rewrite_system.txt").read_text(encoding="utf-8")
        user = _user_prompt(script, index, plan, instructions)
        problems: list[str] = []
        for attempt in range(1, self.attempts + 1):
            again = f"\nTa version précédente ne respectait pas : {' ; '.join(problems)}" if problems else ""
            answer = self.llm.parse(system, user + again, _Answer)
            if answer.impossible.strip():
                raise RuntimeError(f"Consigne impossible pour ce plan : {answer.impossible.strip()}")
            problems = _problems(script, index, plan, answer)
            if not problems:
                return _proposal(plan, instructions, answer)
            logger.warning(f"Réécriture refusée (essai {attempt}/{self.attempts}) : {problems}")
        raise RuntimeError(
            f"Réécriture impossible pour la scène {index + 1} : {' ; '.join(problems)}. Rien n'a été enregistré."
        )

    def to_french(self, run_dir: Path, plan: Drawing) -> int:
        """Translate the texts not translated yet, and keep them. Returns how many were asked."""
        missing: dict[str, str] = {
            f.id: f.text for f in plan.fields if f.text.strip() and french_of(run_dir, f.text) is None
        }
        if missing:
            found = self._translate("French", missing)
            keep_french(run_dir, {missing[name]: found[name] for name in missing if name in found})
        return len(missing)

    def from_french(self, run_dir: Path, plan: Drawing, french: dict[str, str]) -> Proposal:
        """The French texts the person edited, turned into English: a proposal like a rewrite."""
        current: dict[str, ImageText] = {f.id: f for f in plan.fields}
        unknown = sorted(set(french) - set(current))
        if unknown:
            raise ValueError(f"Ce plan n'envoie pas ce texte : {', '.join(unknown)}")
        changed = {name: text.strip() for name, text in french.items()}
        if not changed or not all(changed.values()):
            raise ValueError("Écrivez le texte à traduire : un champ ne peut pas être vide.")
        found = self._translate("English", changed)
        if not all(found.get(name, "").strip() for name in changed):
            raise RuntimeError("Traduction incomplète. Rien n'a été enregistré : relancez.")
        return Proposal(
            fingerprint=plan.fingerprint,
            fields=[
                ProposedText(
                    id=current[name].id,
                    label=current[name].label,
                    before=current[name].text,
                    after=found[name].strip(),
                    before_fr=french_of(run_dir, current[name].text) or "",
                    after_fr=text,
                )
                for name, text in changed.items()
            ],
        )

    def _translate(self, language: str, texts: dict[str, str]) -> dict[str, str]:
        user = f"Translate into {language}:\n" + "\n".join(f"[{name}] {text}" for name, text in texts.items())
        model = self.settings.assembler.ambience.translate_model
        answer = self.llm.parse(_TRANSLATE, user, _Texts, model=model, max_tokens=2000)
        return {item.id: item.text.strip() for item in answer.fields if item.text.strip()}


def _proposal(plan: Drawing, instructions: str, answer: _Answer) -> Proposal:
    new = {item.id: item for item in answer.fields}
    changes = [
        ProposedText(
            id=field.id,
            label=field.label,
            before=field.text,
            after=new[field.id].english.strip(),
            before_fr=new[field.id].old_french.strip(),
            after_fr=new[field.id].french.strip(),
        )
        for field in plan.fields
        if field.id in new and new[field.id].english.strip() != field.text.strip()
    ]
    if not changes:
        raise RuntimeError("La consigne ne change aucun texte de cette scène. Précisez ce que vous voulez voir.")
    return Proposal(instructions=instructions, fingerprint=plan.fingerprint, fields=changes)


def _problems(script: Script, index: int, plan: Drawing, answer: _Answer) -> list[str]:
    """What can be checked without the network."""
    known: dict[str, str] = {field.id: field.text for field in plan.fields}
    problems = [f"champ inconnu « {item.id} »" for item in answer.fields if item.id not in known]
    problems += [f"champ « {item.id} » vide" for item in answer.fields if item.id in known and not item.english.strip()]
    present = {member.id for member in scene_cast(script, script.scenes[index])} if plan.characters else set()
    for member in script.cast:
        if member.id in present:
            continue
        name = re.compile(rf"(?<!\w){re.escape(member.name)}(?!\w)", re.IGNORECASE)
        added = any(name.search(item.english) and not name.search(known.get(item.id, "")) for item in answer.fields)
        if added and plan.characters:
            problems.append(f"{member.name} est nommé : cochez-le d'abord dans « Personnages présents »")
        elif added:
            problems.append(f"{member.name} est nommé alors que ce plan ne montre aucun personnage")
    return problems


def _user_prompt(script: Script, index: int, plan: Drawing, instructions: str) -> str:
    scene = script.scenes[index]
    cast = scene_cast(script, scene) if plan.characters else []
    lines = [
        f"Plan de l'image : {plan.plan_label}",
        f"Époque et lieu : {script.setting}",
        f"Phrase dite pendant la scène : {scene.text}",
        "Personnages présents : " + ("; ".join(f"{c.name} ({c.look})" for c in cast) if cast else "aucun"),
    ]
    for i in (index - 1, index + 1):
        if 0 <= i < len(script.scenes) and script.scenes[i].shot.frame:
            lines.append(f"Image de la scène voisine {i + 1} : {script.scenes[i].shot.frame}")
    lines += ["", "Textes actuels :", *(f"[{f.id}] {f.label} : {f.text}" for f in plan.fields)]
    lines += ["", f"Consigne : {instructions}"]
    return "\n".join(lines)
