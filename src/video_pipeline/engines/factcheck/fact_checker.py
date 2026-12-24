"""Fact-check a script with Claude and web search.

Two calls are made: Claude first researches every claim with the web search
tool (the answer carries citations), then a second call turns that research
into a structured report. Structured outputs cannot be combined with
citations in a single call.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors.claude import LLMClient
from ...core import events
from ...core.config import Settings
from ...core.hashing import sha256_json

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
    #: Fingerprint of each scene's (text, claims) when it was checked. An older report without it has every
    #: scene checked again (no migration).
    scene_hashes: dict[int, str] = Field(default_factory=dict)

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
    return sha256_json(content, ensure_ascii=False, sort_keys=False, default=None)


def scene_hash(scene: dict[str, Any]) -> str:
    """Fingerprint of what is fact-checked in one scene (its text and claims)."""
    content = (scene.get("text", ""), scene.get("claims", []))
    return sha256_json(content, ensure_ascii=False, sort_keys=False, default=None)


def scene_hashes(script: dict[str, Any]) -> dict[int, str]:
    return {i: scene_hash(scene) for i, scene in enumerate(script.get("scenes", []))}


def changed_scenes(script: dict[str, Any], report: FactCheckReport | None) -> list[int]:
    """Scenes whose text or claims differ from what ``report`` checked (all of them without a usable report).

    No network: this is what a new check would send, and what the app shows as « modifiée ».
    """
    scenes = script.get("scenes", [])
    if report is None or not report.scene_hashes:
        return list(range(len(scenes)))
    return [i for i, scene in enumerate(scenes) if report.scene_hashes.get(i) != scene_hash(scene)]


#: Said of a hook the person wrote herself and kept without a check (#465, Louis's decision). Never « confirmé ».
OWN_WORDS = "Phrase écrite par vous, non vérifiée."


def adopt_hook(
    report: FactCheckReport, before: dict[str, Any], after: dict[str, Any], hook_checks: list[ClaimCheck]
) -> FactCheckReport:
    """The report of ``after``, a script whose hook was just chosen, without asking anything again (#465).

    Scene 0 takes ``hook_checks``; the other scenes the choice edited keep their verdicts (their claims did not
    change). Only a scene that matched the report before the choice is marked as checked: one already modified by
    hand stays to be checked, and so does the report as a whole.
    """
    if not report.scene_hashes:
        return report
    old, new = before.get("scenes", []), after.get("scenes", [])
    hashes = dict(report.scene_hashes)
    checks = list(report.checks)
    for i, scene in enumerate(new):
        if i >= len(old) or hashes.get(i) != scene_hash(old[i]):
            continue
        hashes[i] = scene_hash(scene)
        if i == 0:
            checks = [c.model_copy(update={"scene": 0}) for c in hook_checks] + [c for c in checks if c.scene != 0]
    complete = hashes == scene_hashes(after)
    return report.model_copy(
        update={
            "checks": sorted(checks, key=lambda c: c.scene),
            "scene_hashes": hashes,
            "script_hash": script_hash(after) if complete else report.script_hash,
        }
    )


def own_words_check(sentence: str) -> ClaimCheck:
    return ClaimCheck(
        scene=0, claim=sentence, verdict="unverified", explanation=OWN_WORDS, correction="", source_numbers=[]
    )


class FactChecker:
    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def check(self, script: dict[str, Any], previous: FactCheckReport | None = None) -> FactCheckReport:
        """Check the claims of ``script``; with ``previous``, only the scenes that changed since it.

        The verdicts of the other scenes are kept as they are (a new web search does not always say the same
        thing), the sources are merged and renumbered, and the user's acceptance is withdrawn as soon as a
        scene is checked again: it was about the old text.
        """
        if previous is not None and previous.scene_hashes:
            targets = changed_scenes(script, previous)
            if not targets:
                # Nothing to ask. A scene removed by hand only drops its verdicts.
                if previous.script_hash == script_hash(script):
                    return previous
                return self._merge(script, previous, [], [], [])
        else:
            previous, targets = None, list(range(len(script.get("scenes", []))))
        new_checks, new_sources = self._ask(script, targets)
        if previous is None:
            report = FactCheckReport(
                script_hash=script_hash(script),
                checks=new_checks,
                sources=new_sources,
                scene_hashes=scene_hashes(script),
            )
        else:
            report = self._merge(script, previous, targets, new_checks, new_sources)
        logger.info(
            f"Faits : {len(report.checks)} vérifiés, {len(report.false_claims)} faux, "
            f"{len(report.doubtful_claims)} douteux ou non vérifiés"
        )
        return report

    @staticmethod
    def _merge(
        script: dict[str, Any],
        previous: FactCheckReport,
        targets: list[int],
        new_checks: list[ClaimCheck],
        new_sources: list[dict[str, str]],
    ) -> FactCheckReport:
        """Previous verdicts of the unchanged scenes + new ones, with one numbered, de-duplicated source list."""
        count = len(script.get("scenes", []))
        merged: list[dict[str, str]] = []
        numbers: dict[str, int] = {}

        def renumber(check: ClaimCheck, origin: list[dict[str, str]]) -> ClaimCheck:
            picked: list[int] = []
            for n in check.source_numbers:
                if not 1 <= n <= len(origin):
                    continue
                source = origin[n - 1]
                key = source.get("url") or source.get("title", "")
                if key not in numbers:
                    merged.append(source)
                    numbers[key] = len(merged)
                if numbers[key] not in picked:
                    picked.append(numbers[key])
            return check.model_copy(update={"source_numbers": picked})

        kept = [c for c in previous.checks if c.scene < count and c.scene not in targets]
        fresh = [c for c in new_checks if c.scene in targets]
        checks = [renumber(c, previous.sources) for c in kept] + [renumber(c, new_sources) for c in fresh]
        for source in new_sources:  # the sources found now are all kept, even if no check points to them
            key = source.get("url") or source.get("title", "")
            if key not in numbers:
                merged.append(source)
                numbers[key] = len(merged)
        return FactCheckReport(
            script_hash=script_hash(script),
            checks=sorted(checks, key=lambda c: c.scene),
            sources=merged,
            accepted_by_user=previous.accepted_by_user and not targets,
            scene_hashes=scene_hashes(script),
        )

    def _ask(self, script: dict[str, Any], scenes: list[int]) -> tuple[list[ClaimCheck], list[dict[str, str]]]:
        """The two Claude calls (web research, then structured report) for ``scenes`` only."""
        cfg = self.settings.factcheck
        claims_text = self._claims_text(script, scenes)
        logger.info(f"Vérification des faits avec recherche web ({len(scenes)} scène(s))")
        events.progress("factcheck", "Recherche des sources sur le web", phase="search")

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
        events.progress("factcheck", "Rédaction des verdicts", phase="report")
        result = self.llm.parse(
            "Tu transformes une recherche de vérification des faits en rapport structuré. "
            "N'ajoute aucune information absente de la recherche.",
            f"Affirmations :\n{claims_text}\n\nRecherche :\n{research}\n\n"
            f"Sources numérotées :\n{numbered or '(aucune)'}",
            FactCheckResult,
            model=cfg.model,
        )
        return result.checks, sources

    @staticmethod
    def _claims_text(script: dict[str, Any], only: list[int] | None = None) -> str:
        """The claims sent to Claude, under their original scene number (``only``: those scenes)."""
        lines = []
        for i, scene in enumerate(script.get("scenes", [])):
            if only is not None and i not in only:
                continue
            claims = scene.get("claims") or [scene.get("text", "")]
            lines.append(f"Scène {i} (texte : « {scene.get('text', '')} ») :")
            lines += [f"  - {claim}" for claim in claims]
        return "\n".join(lines)
