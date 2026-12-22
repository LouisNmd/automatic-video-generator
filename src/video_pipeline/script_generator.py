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
from .script_rewrite import RewriteAnswer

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

        self._read_as_viewer(script, output_path.parent)

        # The editor's prompt fields are never written by generation: they stay out of script.json until edited.
        data = self._dump(script)
        for scene in data["scenes"]:
            if (scene.get("staging") or {}).get("subject") == "object":
                scene["staging"]["lit_default"] = True
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            f"Script saved to {output_path} ({len(script.scenes)} scènes, "
            f"~{estimated_duration(script, settings):.0f}s estimées)"
        )
        return data

    def _read_as_viewer(self, script: Script, run_dir: Path) -> None:
        """The naive-viewer reading, saved in review.json. Nothing is rewritten here (#299): the person decides.

        The reading never blocks the writing: when it fails, the script is kept and a warning says so.
        """
        review_path = run_dir / rs.REVIEW
        if not self.settings.review.enabled:
            review_path.unlink(missing_ok=True)  # a reading of a previous script says nothing about this one
            return
        try:
            events.progress("script", "Relecture comme un spectateur qui ne sait rien", phase="review")
            self.reviewer.record(self._dump(script), run_dir)
        except Exception as e:
            review_path.unlink(missing_ok=True)
            logger.warning(f"Relecture impossible, script enregistré sans relecture : {e}")

    def rewrite_points(
        self, script: Script, review: Review | None, topic: str, brief: str = "", instructions: str = ""
    ) -> RewriteAnswer | None:
        """The rewrite asked by the person (#299, #360), one call. ``None`` when it fails.

        Args:
            review: the reading whose points are to fix; None to follow the instructions alone.
            instructions: what the person asks in their own words.
        """
        asked: list[str] = []
        if review is not None:
            points = [
                f"- scène d'index {issue.scene} ({issue.kind}) : {issue.explanation} Proposition : {issue.suggestion}"
                for issue in review.issues
            ]
            missed = [
                f"- information du plan non comprise : {script.essentials[i].fact}"
                for i in review.missed_essentials
                if i < len(script.essentials)
            ]
            asked.append(
                "Un spectateur qui découvrait la vidéo sans rien savoir du sujet, en n'entendant que la voix, "
                f"a compris ceci : {review.summary}\n\nIl signale ces points :\n"
                + "\n".join(points + missed)
                + "\n\nCorrige ces points, et seulement les raccords que cela impose."
            )
        if instructions:
            asked.append(
                "Consigne de la personne qui publie la vidéo :\n"
                f"«\n{instructions}\n»\n"
                "Dans cette consigne, les scènes sont numérotées à partir de 1 : « scène 3 » est l'index 2. "
                "C'est une demande de style ou de contenu, pas un fait vérifié : un fait nouveau va dans `claims`, "
                "il sera vérifié. Tes règles (exactitude, mots par scène, nombre de scènes) restent prioritaires. "
                "Ne modifie que ce que la consigne demande, plus les raccords nécessaires."
            )
        prompt = (
            f"{self._user_prompt(topic, brief)}\n\nVoici le script que tu as écrit (les index partent de 0) :\n"
            f"{json.dumps(self._dump(script), ensure_ascii=False, indent=2)}\n\n"
            + "\n\n".join(asked)
            + "\n\nCohérence : relis tout le script avec tes nouvelles phrases et vérifie le raccord de chacune avec "
            "la scène d'avant et celle d'après (lien logique, mot de liaison, pronom dont le nom vient d'être dit) ; "
            "qu'une personne, un lieu ou un mot reste présenté avant d'être réutilisé ; qu'aucune information, image "
            "ou mot de relance n'est répété ; que la chute répond toujours à l'accroche et que chaque information de "
            "`essentials` est toujours dite. Si un raccord l'exige, retouche une autre scène le moins possible, "
            "jamais pour le style, et donne la raison dans `reason`. Indique dans `depends_on` les scènes proposées "
            "qui ne vont pas l'une sans l'autre. La scène d'index 0 ne change jamais pour un simple raccord."
            "\n\nRenvoie uniquement les scènes dont le texte change."
        )
        try:
            return self.llm.parse(
                self._load_system_prompt(), prompt, RewriteAnswer, max_tokens=self.settings.llm.script_max_output_tokens
            )
        except Exception as e:
            logger.warning(f"Réécriture ciblée impossible : {e}")
            return None

    @staticmethod
    def _dump(script: Script) -> dict[str, Any]:
        data = script.model_dump(exclude={"scenes": {"__all__": {"image_prompt", "motion_prompt"}}})
        for scene in data["scenes"]:
            if scene.get("staging") and scene["staging"].get("lit_default") is None:
                scene["staging"].pop("lit_default", None)
        return data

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
