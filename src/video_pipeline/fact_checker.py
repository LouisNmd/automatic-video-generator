"""Fact-check a script with Claude and web search.

Two calls are made: Claude first researches every claim with the web search
tool (the answer carries citations), then a second call turns that research
into a structured report. Structured outputs cannot be combined with
citations in a single call.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from .config import Settings
from .llm import LLMClient

Verdict = Literal["confirmed", "doubtful", "false", "unverified"]

VERDICT_LABELS = {
    "confirmed": "confirmé",
    "doubtful": "douteux",
    "false": "FAUX",
    "unverified": "non vérifié",
}


class ClaimCheck(BaseModel):
    scene: int = Field(description="Numéro de la scène (à partir de 0).")
    claim: str = Field(description="L'affirmation vérifiée, telle que dans le script.")
    verdict: Verdict = Field(
        description=(
            "confirmed : confirmé par des sources fiables ; doubtful : contesté, imprécis ou légende ; "
            "false : contredit par les sources ; unverified : aucune source trouvée."
        )
    )
    explanation: str = Field(description="Explication courte en français.")
    correction: str = Field(description="Formulation corrigée proposée, ou chaîne vide si inutile.")
    source_numbers: list[int] = Field(description="Numéros des sources de la liste fournie qui appuient le verdict.")


class FactCheckResult(BaseModel):
    checks: list[ClaimCheck]


class FactCheckReport(BaseModel):
    script_hash: str
    checks: list[ClaimCheck]
    sources: list[dict[str, str]]
    #: Set by the user (``--accept-factcheck``) to go on despite false claims.
    accepted_by_user: bool = False

    @property
    def false_claims(self) -> list[ClaimCheck]:
        return [c for c in self.checks if c.verdict == "false"]

    @property
    def doubtful_claims(self) -> list[ClaimCheck]:
        return [c for c in self.checks if c.verdict in ("doubtful", "unverified")]

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> FactCheckReport:
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def to_markdown(self) -> str:
        lines = ["# Vérification des faits", ""]
        for check in self.checks:
            lines.append(f"- **Scène {check.scene} — {VERDICT_LABELS[check.verdict]}** : {check.claim}")
            lines.append(f"  - {check.explanation}")
            if check.correction:
                lines.append(f"  - Correction proposée : {check.correction}")
            for n in check.source_numbers:
                if 1 <= n <= len(self.sources):
                    source = self.sources[n - 1]
                    lines.append(f"  - Source : [{source['title']}]({source['url']})")
        return "\n".join(lines) + "\n"


def script_hash(script: dict[str, Any]) -> str:
    """Fingerprint of what is fact-checked (scene texts and claims)."""
    content = [(scene.get("text", ""), scene.get("claims", [])) for scene in script.get("scenes", [])]
    return hashlib.sha256(json.dumps(content, ensure_ascii=False).encode("utf-8")).hexdigest()


class FactChecker:
    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def check(self, script: dict[str, Any]) -> FactCheckReport:
        cfg = self.settings.factcheck
        claims_text = self._claims_text(script)
        logger.info("Vérification des faits avec recherche web")

        research, sources = self.llm.research(
            "Tu es un vérificateur de faits rigoureux, spécialiste d'histoire. "
            "Pour chaque affirmation, cherche des sources fiables (encyclopédies, institutions, historiens, "
            "presse de référence) et dis si elle est exacte. Signale les légendes présentées comme des faits, "
            "les dates ou chiffres inexacts et les exagérations. Réponds en français.",
            "Vérifie ces affirmations extraites du script d'une vidéo :\n\n" + claims_text,
            model=cfg.model,
            max_searches=cfg.max_searches,
        )
        numbered = "\n".join(f"[{i}] {s['title']} — {s['url']}" for i, s in enumerate(sources, 1))
        result = self.llm.parse(
            "Tu transformes une recherche de vérification des faits en rapport structuré. "
            "N'ajoute aucune information absente de la recherche.",
            f"Affirmations :\n{claims_text}\n\nRecherche :\n{research}\n\n"
            f"Sources numérotées :\n{numbered or '(aucune)'}",
            FactCheckResult,
            model=cfg.model,
        )
        report = FactCheckReport(script_hash=script_hash(script), checks=result.checks, sources=sources)
        logger.info(
            f"Faits : {len(report.checks)} vérifiés, {len(report.false_claims)} faux, "
            f"{len(report.doubtful_claims)} douteux ou non vérifiés"
        )
        return report

    @staticmethod
    def _claims_text(script: dict[str, Any]) -> str:
        lines = []
        for i, scene in enumerate(script.get("scenes", [])):
            claims = scene.get("claims") or [scene.get("text", "")]
            lines.append(f"Scène {i} (texte : « {scene.get('text', '')} ») :")
            lines += [f"  - {claim}" for claim in claims]
        return "\n".join(lines)
