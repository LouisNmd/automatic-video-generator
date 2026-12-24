"""Script generator: a true historical story told as a hand-drawn cartoon short (Claude)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from loguru import logger

from . import events
from . import run_state as rs
from .config import Settings, resource_path, with_duration
from .llm import LLMClient
from .rhythm import limit_key_words
from .script_models import MAX_CAST, Emotion, Script, estimated_duration, first_sentence, validate_script
from .script_review import Review, ScriptReviewer
from .script_rewrite import RewriteAnswer, apply_rewrite, build_proposal
from .script_style import guard_facts
from .visuals import load_script

PROMPT_COMMENT = ";;"


def load_system_prompt(name: str) -> str:
    """A prompt of ``prompts/`` as it is sent: without its comments, with the image rules it shares (#434)."""
    text = resource_path(f"prompts/{name}").read_text(encoding="utf-8")
    if "{image_rules}" in text:
        text = text.replace("{image_rules}", resource_path("prompts/image_rules.txt").read_text(encoding="utf-8"))
    return strip_prompt_comments(text)


def strip_prompt_comments(text: str) -> str:
    """Remove the lines that start with ``;;``: the sources of the rules (``docs/attention-sources.md``) are written
    next to each rule in the prompt file, and never sent to the model."""
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(PROMPT_COMMENT))


@dataclass(frozen=True)
class Idea:
    """What goes with the subject of a video (#438), as chosen on « Nouvelle vidéo »."""

    angle: str = ""
    context: str = ""
    #: ``awe``, ``surprise``, ``tension`` or empty (Claude chooses).
    emotion: str = ""


_EMOTIONS = {"awe": "émerveillement", "surprise": "surprise", "tension": "tension"}


class ScriptGenerator:
    """Generate structured scripts for faceless videos."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None, attempts: int = 3) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.attempts = attempts
        self.reviewer = ScriptReviewer(settings, self.llm)

    def generate(
        self,
        topic: str,
        output_path: Path,
        brief: str = "",
        duration: tuple[int, int] | None = None,
        idea: Idea | None = None,
    ) -> dict[str, Any]:
        """Generate a script that passes :func:`validate_script` and save it as JSON.

        When a draft breaks a rule (number of scenes, length…), Claude is asked
        again with the list of problems. ``duration`` is the duration of this video when it has its own: it
        replaces the settings' one, and the number of scenes follows it.
        """
        settings = with_duration(self.settings, duration)
        logger.info(f"Generating script for topic: {topic}")
        system = self._load_system_prompt()
        user = self._user_prompt(topic, brief, settings, idea)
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
            limit_key_words(script, settings.project.max_key_words)
            problems = validate_script(script, settings, require_motion=True)
            if not problems:
                break
            logger.warning(f"Script refusé (essai {attempt}/{self.attempts}) : {'; '.join(problems)}")

        assert script is not None
        if problems:
            logger.warning("Script conservé malgré : " + "; ".join(problems))

        script = self._restyle(script, topic, brief, settings, output_path.parent, idea)
        if idea and idea.emotion in _EMOTIONS:
            script.emotion = cast(Emotion, idea.emotion)
        self._read_as_viewer(script, output_path.parent)

        # The editor's prompt fields are never written by generation: they stay out of script.json until edited.
        data = self._dump(script)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            f"Script saved to {output_path} ({len(script.scenes)} scènes, "
            f"~{estimated_duration(script, settings):.0f}s estimées)"
        )
        return data

    def _restyle(
        self, script: Script, topic: str, brief: str, settings: Settings, run_dir: Path, idea: Idea | None = None
    ) -> Script:
        """The style pass (#369): one call, once, never blocking. The draft is kept in ``script.draft.json``.

        A scene whose numbers or names moved keeps its first text (and those linked to it); a rule newly broken
        keeps the whole draft.
        """
        draft_path = run_dir / rs.DRAFT_SCRIPT
        draft_path.unlink(missing_ok=True)
        if not settings.project.style_pass:
            return script
        draft = self._dump(script)
        run_dir.mkdir(parents=True, exist_ok=True)
        draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        style = settings.project.writing_style.strip()
        prompt = (
            f"{self._user_prompt(topic, brief, settings, idea)}\n\nVoici le script que tu viens d'écrire (les index "
            f"partent de 0) :\n{json.dumps(draft, ensure_ascii=False, indent=2)}\n\n"
            "Reprends seulement le style des textes dits par la voix, sur le script entier.\n"
            + (f"Style voulu :\n«\n{style}\n»\n" if style else "")
            + "Relis tout à voix haute d'un bout à l'autre : relie les phrases, varie leur construction, amène chaque "
            "information avant de t'en servir. AUCUN fait ajouté, retiré ou modifié : chiffres, dates, noms, causes "
            "et réserves (« selon la légende ») restent les mêmes, chaque information de `essentials` reste dite et "
            "chaque texte dit toujours ce que montre son plan. La scène d'index 0 peut changer, avec les règles de "
            f"l'accroche ({settings.project.max_hook_words} mots maximum) : une question reste la même "
            "question, avec le même élément cité. La limite de "
            f"{settings.project.max_scene_words} mots par scène et le total restent prioritaires. Indique dans "
            "`depends_on` les scènes qui ne vont pas l'une sans l'autre.\n\n"
            "Renvoie uniquement les scènes dont le texte change."
        )
        try:
            events.progress("script", "Travail du style", phase="style")
            answer = self.llm.parse(
                self._load_system_prompt(), prompt, RewriteAnswer, max_tokens=settings.llm.script_max_output_tokens
            )
            proposal = build_proposal(draft, answer, "", hook_locked=False, hook_flagged=False)
            kept, refused = guard_facts(draft, proposal)
            for reason in refused:
                logger.warning(f"Passe de style : premier jet gardé pour la {reason}")
            new = load_script(apply_rewrite(draft, kept))
            old_problems = validate_script(script, settings, require_motion=True)
            added = [p for p in validate_script(new, settings, require_motion=True) if p not in old_problems]
        except Exception as e:
            logger.warning(f"Passe de style impossible, premier jet gardé : {e}")
            return script
        if added:
            logger.warning("Passe de style refusée, premier jet gardé : " + " ; ".join(added))
            return script
        if any(scene.index == 0 for scene in kept):
            new.hook = first_sentence(new.scenes[0].text).strip()
        logger.info(f"Passe de style : {len(kept)} scène(s) retouchée(s)")
        return new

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
        self,
        script: Script,
        review: Review | None,
        topic: str,
        brief: str = "",
        instructions: str = "",
        idea: Idea | None = None,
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
                "Elle l'emporte sur le style d'écriture. C'est une demande de style ou de contenu, pas un fait "
                "vérifié : un fait nouveau va dans `claims`, "
                "il sera vérifié. Tes règles (exactitude, mots par scène, nombre de scènes) restent prioritaires. "
                "Ne modifie que ce que la consigne demande, plus les raccords nécessaires."
            )
        prompt = (
            f"{self._user_prompt(topic, brief, idea=idea)}\n\n"
            "Voici le script que tu as écrit (les index partent de 0) :\n"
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
        return script.model_dump(exclude={"scenes": {"__all__": {"image_prompt", "motion_prompt"}}})

    def _user_prompt(
        self, topic: str, brief: str = "", settings: Settings | None = None, idea: Idea | None = None
    ) -> str:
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
        idea = idea or Idea()
        blocks = ""
        if idea.angle.strip():
            blocks += f"Angle à suivre :\n{idea.angle.strip()}\n\n"
        if idea.context.strip():
            blocks += (
                f"Contexte (non vérifié) :\n{idea.context.strip()}\n"
                "Il aide à comprendre l'histoire, sans obliger à tout raconter.\n\n"
            )
        if blocks:
            blocks += (
                "Ce sont des pistes à confirmer, jamais des faits établis : la vérification des faits passe après.\n\n"
            )
        if idea.emotion in _EMOTIONS:
            blocks += f"Émotion visée : {_EMOTIONS[idea.emotion]} (champ `emotion` = {idea.emotion}).\n\n"
        # [R14] [hypothèse] ``varied`` is a test, never the default.
        pacing = (
            "Rythme varié : des scènes courtes (6 à 10 mots) pendant la montée de stakes, puis une scène nettement "
            "plus longue (14 à 18 mots) juste avant la chute, sans sortir de la durée totale. "
            f"Une scène de moins de {settings.clips.min_duration} secondes coûte autant à animer qu'une scène de "
            f"{settings.clips.min_duration} secondes : ne multiplie pas les très courtes.\n"
            if settings.project.pacing == "varied"
            else ""
        )
        style = settings.project.writing_style.strip()
        writing = (
            "Style d'écriture voulu par la personne qui publie (jamais au détriment de l'exactitude, de la clarté ni "
            f"des limites) :\n«\n{style}\n»\n\n"
            if style
            else ""
        )
        return (
            f"Sujet : {topic}\n\n"
            f"{writing}"
            f"{angle}"
            f"{blocks}"
            f"Contraintes : {min_scenes} à {max_scenes} scènes ; "
            f"entre {round(low * rate)} et {round(high * rate)} mots au total "
            f"(voix-off de {low} à {high} secondes) ; "
            f"{settings.project.max_scene_words} mots maximum par scène ; "
            f"le hook (première phrase) fait {settings.project.max_hook_words} mots maximum, sans date ; "
            f"1 à {MAX_CAST} personnages dans cast ; les beats suivent l'ordre hook, context, stakes, turn, payoff."
            f"{chr(10) + pacing.rstrip() if pacing else ''}"
        )

    def _load_system_prompt(self) -> str:
        prompt = load_system_prompt("script_system.txt")
        return prompt.replace("{max_key_words}", str(self.settings.project.max_key_words))
