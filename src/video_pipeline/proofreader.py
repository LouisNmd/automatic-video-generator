"""Spelling and grammar reading of the spoken texts (#303): proposals only, nothing is applied without a click.

The model is trusted for nothing: :func:`refusal` drops any proposal that touches a number, a date, a proper name,
a key word or an audio tag, or that rewrites instead of correcting. The record (``proofreading.json``) is outside
every stage fingerprint, so reading never invalidates anything.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from .core.config import Settings
from .core.script_models import spoken_words
from .llm import LLMClient
from .motion_writer import write_json_atomic

PROOFREADING = "proofreading.json"
_TAG = re.compile(r"\[[^\]]*\]")
_WORD = re.compile(r"[\w-]+")
_NUMBER = re.compile(
    r"\d|^(zéro|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|"
    r"trente|quarante|cinquante|soixante|cent|mille|million|milliard|premier|janvier|février|mars|avril|mai|juin|"
    r"juillet|août|septembre|octobre|novembre|décembre)s?(-.+)?$"
)

SYSTEM = (
    "Tu es correcteur. On te donne les textes, numérotés à partir de 0, lus par la voix d'une courte vidéo en "
    "français. Propose uniquement les corrections de fautes certaines d'orthographe, de grammaire, de ponctuation "
    "ou de typographie. Aucune reformulation, aucun changement de style, de mot, de nombre, de date ou de nom. "
    "`before` est le passage fautif recopié exactement (quelques mots), `after` le même passage corrigé. Ne touche "
    "jamais aux indications entre crochets. Liste vide s'il n'y a aucune faute."
)


class Fix(BaseModel):
    scene: int = Field(description="Numéro de la scène, à partir de 0.")
    before: str = Field(description="Le passage fautif, recopié exactement.")
    after: str = Field(description="Le même passage corrigé.")
    kind: Literal["orthographe", "grammaire", "ponctuation", "typographie"]
    reason: str = Field(description="La faute, en quelques mots.")


class Proofreading(BaseModel):
    fixes: list[Fix]


class ProofreadingRecord(BaseModel):
    texts_hash: str
    fixes: list[Fix] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> ProofreadingRecord | None:
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


def _texts(script: dict[str, Any]) -> list[str]:
    return [str(scene.get("text", "")) for scene in script.get("scenes", [])]


def texts_hash(script: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(_texts(script), ensure_ascii=False).encode("utf-8")).hexdigest()


def _numbers(text: str) -> Counter[str]:
    # « un » and « une » are articles far more often than numbers: they are left to the word count.
    words = [w.lower() for w in _WORD.findall(text)]
    return Counter(w for w in words if w not in ("un", "une") and _NUMBER.search(w))


def _names(text: str) -> Counter[str]:
    """Capitalised words that do not open a sentence."""
    found: Counter[str] = Counter()
    for match in _WORD.finditer(text):
        start = text[: match.start()].rstrip(' «"“(')
        if match.group()[0].isupper() and start and start[-1] not in ".!?…:]":
            found[match.group()] += 1
    return found


def _key_words(script: dict[str, Any], index: int) -> set[str]:
    words = set(_WORD.findall(str(script["scenes"][index].get("emphasis") or "").lower()))
    for essential in script.get("essentials") or []:
        if isinstance(essential, dict) and index in (essential.get("scenes") or []):
            words |= {w for w in _WORD.findall(str(essential.get("fact", "")).lower()) if len(w) >= 5}
    return words


def refusal(script: dict[str, Any], fix: Fix) -> str | None:
    """Why ``fix`` must not be offered (None: it is a plain correction)."""
    texts = _texts(script)
    if not 0 <= fix.scene < len(texts):
        return "scène inconnue"
    text = texts[fix.scene]
    if not fix.before or fix.before == fix.after or fix.before not in text:
        return "passage introuvable tel quel"
    new = text.replace(fix.before, fix.after, 1)
    if _TAG.findall(text) != _TAG.findall(new):
        return "indication audio modifiée"
    if _numbers(text) != _numbers(new):
        return "nombre ou date modifié"
    if _names(text) != _names(new):
        return "nom propre modifié"
    lost = set(_WORD.findall(fix.before.lower())) - set(_WORD.findall(fix.after.lower()))
    if lost & _key_words(script, fix.scene):
        return "mot clé de la scène modifié"
    if abs(len(spoken_words(new)) - len(spoken_words(text))) > 1 or abs(len(new) - len(text)) > max(
        4, len(text) * 0.15
    ):
        return "c'est une réécriture, pas une correction"
    return None


class Proofreader:
    def __init__(self, llm: LLMClient, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    def check(self, script: dict[str, Any], run_dir: Path) -> ProofreadingRecord:
        """One call; the proposals that pass the guards are saved in ``proofreading.json``."""
        asked = "\n".join(f"Scène {i} : {text}" for i, text in enumerate(_texts(script)))
        answer = self.llm.parse(SYSTEM, asked, Proofreading, model=self.settings.proofreading.model)
        kept = []
        for fix in answer.fixes:
            why = refusal(script, fix)
            if why:
                logger.info(f"Correction écartée (scène {fix.scene + 1}, « {fix.before} ») : {why}")
            else:
                kept.append(fix)
        record = ProofreadingRecord(texts_hash=texts_hash(script), fixes=kept)
        write_json_atomic(run_dir / PROOFREADING, record.model_dump())
        return record
