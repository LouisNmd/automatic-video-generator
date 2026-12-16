"""Script generator: a true historical story told as a hand-drawn cartoon short (Claude)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

from . import events
from . import run_state as rs
from .config import Settings, resource_path, with_duration
from .llm import LLMClient
from .script_models import MAX_CAST, Script, estimated_duration, validate_script
from .script_review import Review, ScriptReviewer

PROMPT_COMMENT = ";;"


def strip_prompt_comments(text: str) -> str:
    """Remove the lines that start with ``;;``: the sources of the rules (``docs/attention-sources.md``) are written
    next to each rule in the prompt file, and never sent to the model."""
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(PROMPT_COMMENT))


class ScriptGenerator:
    """Generate structured scripts for faceless videos."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 3) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts
        self.reviewer = ScriptReviewer(settings, self.llm)

    def generate(
        self, topic: str, output_path: Path, brief: str = "", duration: tuple[int, int] | None = None
    ) -> dict[str, Any]:
        """Generate a script that passes :func:`validate_script` and save it as JSON.

        When a draft breaks a rule (number of scenes, length…), Claude is asked
        again with the list of problems. ``duration`` is the duration of this video when it has its own: it
        replaces the settings' one, and the number of scenes follows it.
        """
        settings = with_duration(self.settings, duration)
        logger.info(f"Generating script for topic: {topic}")
        system = self._load_system_prompt()
        user = self._user_prompt(topic, brief, settings)
        problems: list[str] = []
        script: Script | None = None

        for attempt in range(1, self.attempts + 1):
            events.progress(
                "script",
                "Écriture du script"
                if attempt == 1
                else f"Nouvel essai ({attempt}/{self.attempts}) : règles à respecter",
                phase="writing",
            )
            prompt = user
            if problems:
                prompt += "\n\nTa version précédente ne respectait pas ces règles, corrige-les :\n- " + "\n- ".join(
                    problems
                )
            script = self.llm.parse(system, prompt, Script, max_tokens=settings.llm.script_max_output_tokens)
            problems = validate_script(script, settings, require_motion=True)
            if not problems:
                break
            logger.warning(f"Script refusé (essai {attempt}/{self.attempts}) : {'; '.join(problems)}")

        assert script is not None
        if problems:
            logger.warning("Script conservé malgré : " + "; ".join(problems))

        script = self._review_and_rewrite(script, problems, output_path.parent, system, user, settings)

        # The editor's prompt fields are never written by generation: they stay out of script.json until edited.
        data = self._dump(script)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            f"Script saved to {output_path} ({len(script.scenes)} scènes, "
            f"~{estimated_duration(script, settings):.0f}s estimées)"
        )
        return data

    def _review_and_rewrite(
        self, script: Script, problems: list[str], run_dir: Path, system: str, user: str, settings: Settings
    ) -> Script:
        """The naive-viewer reading, at most one targeted rewrite, then the final reading (saved in review.json).

        The reading never blocks the writing: when it fails, the script is kept and a warning says so. The
        rewrite is never repeated (no loop) and is dropped when it breaks more rules than the original.
        """
        review_path = run_dir / rs.REVIEW
        if not self.settings.review.enabled:
            review_path.unlink(missing_ok=True)  # a reading of a previous script says nothing about this one
            return script
        try:
            events.progress("script", "Relecture comme un spectateur qui ne sait rien", phase="review")
            record = self.reviewer.record(self._dump(script), run_dir)
            if self.settings.review.auto_rewrite and record.has_findings:
                events.progress("script", "Réécriture ciblée des points flous", phase="rewriting")
                logger.info("La relecture signale des points flous : une réécriture ciblée, une seule fois")
                rewritten = self._rewrite(script, record.review, system, user)
                if rewritten is not None and len(validate_script(rewritten, settings, require_motion=True)) <= len(
                    problems
                ):
                    script = rewritten
                    events.progress("script", "Seconde relecture", phase="review")
                    self.reviewer.record(self._dump(script), run_dir, rewritten=True)
                else:
                    logger.warning("La réécriture ciblée est refusée (règles non respectées) : script d'origine gardé")
                    self.reviewer.record(self._dump(script), run_dir)
        except Exception as e:
            review_path.unlink(missing_ok=True)
            logger.warning(f"Relecture impossible, script enregistré sans relecture : {e}")
        return script

    def _rewrite(self, script: Script, review: Review, system: str, user: str) -> Script | None:
        """One Claude call that fixes only the points found by the reader. ``None`` when it fails."""
        points = [
            f"- scène {issue.scene} ({issue.kind}) : {issue.explanation} Proposition : {issue.suggestion}"
            for issue in review.issues
        ]
        missed = [
            f"- information du plan non comprise : {script.essentials[i].fact}"
            for i in review.missed_essentials
            if i < len(script.essentials)
        ]
        prompt = (
            f"{user}\n\nVoici le script que tu as écrit :\n"
            f"{json.dumps(self._dump(script), ensure_ascii=False, indent=2)}\n\n"
            "Un spectateur qui découvrait la vidéo sans rien savoir du sujet, en n'entendant que la voix, "
            f"a compris ceci : {review.summary}\n\nIl signale ces points :\n" + "\n".join(points + missed) + "\n\n"
            "Corrige UNIQUEMENT ces points : garde le reste du script tel quel (scènes, plans, personnages), "
            "respecte toutes les règles et les limites de mots, et renvoie le script complet."
        )
        try:
            return self.llm.parse(system, prompt, Script, max_tokens=self.settings.llm.script_max_output_tokens)
        except Exception as e:
            logger.warning(f"Réécriture ciblée impossible : {e}")
            return None

    @staticmethod
    def _dump(script: Script) -> dict[str, Any]:
        return script.model_dump(exclude={"scenes": {"__all__": {"image_prompt", "motion_prompt"}}})

    def _user_prompt(self, topic: str, brief: str = "", settings: Settings | None = None) -> str:
        settings = settings or self.settings
        low, high = settings.project.target_duration_seconds
        min_scenes, max_scenes = settings.project.scene_count
        rate = settings.project.words_per_second
        # The brief comes from a theme suggestion that nobody checked: an idea to keep, never a fact.
        angle = (
            "Angle à suivre (piste proposée, pas un fait vérifié : la vérification des faits passe après) :\n"
            f"{brief.strip()}\n"
            "Garde cette idée et cet angle. Une accroche proposée n'est qu'une inspiration : écris ta propre "
            "accroche, en respectant les contraintes ci-dessous, qui restent prioritaires.\n\n"
            if brief.strip()
            else ""
        )
        # [R14] [hypothèse] ``varied`` is a test, never the default.
        pacing = (
            "Rythme varié : des scènes courtes (6 à 10 mots) pendant la montée de stakes, puis une scène nettement "
            "plus longue (14 à 18 mots) juste avant la chute, sans sortir de la durée totale. "
            f"Une scène de moins de {settings.clips.min_duration} secondes coûte autant à animer qu'une scène de "
            f"{settings.clips.min_duration} secondes : ne multiplie pas les très courtes.\n"
            if settings.project.pacing == "varied"
            else ""
        )
        return (
            f"Sujet : {topic}\n\n"
            f"{angle}"
            f"Contraintes : {min_scenes} à {max_scenes} scènes ; "
            f"entre {round(low * rate)} et {round(high * rate)} mots au total "
            f"(voix-off de {low} à {high} secondes) ; "
            f"{settings.project.max_scene_words} mots maximum par scène ; "
            f"le hook (première phrase) fait {settings.project.max_hook_words} mots maximum, sans date ; "
            f"1 à {MAX_CAST} personnages dans cast ; les beats suivent l'ordre hook, context, stakes, turn, payoff."
            f"{chr(10) + pacing.rstrip() if pacing else ''}"
        )

    @staticmethod
    def _load_system_prompt() -> str:
        return strip_prompt_comments(resource_path("prompts/script_system.txt").read_text(encoding="utf-8"))
