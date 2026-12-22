"""Attention relances, truthful connectors and key words of a script written by Claude (ticket #83)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.config import Settings
from video_pipeline.rhythm import (
    EMPHASIS_MAX_SHARE,
    PAYOFF_MAX_SCENES,
    connectors_in,
    emphasis_problems,
    essential_emphasis_problems,
    peak_end_problems,
    rhythm_problems,
    sequel_problems,
)
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import Scene, Script, validate_script
from video_pipeline.script_review import SYSTEM

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
PROMPT = Path("prompts/script_system.txt").read_text(encoding="utf-8")


def _script(texts: dict[int, str] | None = None, emphasis: dict[int, str | None] | None = None) -> Script:
    data = copy.deepcopy(EXAMPLE)
    if emphasis is not None:  # a choice of key words replaces the example's ones; none keeps them (#108)
        for scene in data["scenes"]:
            scene["emphasis"] = None
    for index, text in (texts or {}).items():
        data["scenes"][index]["text"] = text
    for index, word in (emphasis or {}).items():
        data["scenes"][index]["emphasis"] = word
    return Script.model_validate(data)


def _generated(script: Script) -> list[str]:
    """Problems of the rhythm only, as for a script just written by Claude."""
    return rhythm_problems(script)


# ------------------------------------------------------------------ connectors


def test_connectors_are_found_at_the_start_of_a_sentence() -> None:
    assert connectors_in("Et là… tout bascule.") == ["et la"]
    assert connectors_in("Problème : le roi est aussi chef de l'Église.") == ["probleme"]
    assert connectors_in("Il part. Sauf que personne ne le suit.") == ["sauf que"]
    assert connectors_in("Pourtant, la loi existait.") == ["pourtant"]
    assert connectors_in("Alors il décide de partir. Mais voilà : rien ne marche.") == ["alors", "mais voila"]


def test_a_word_inside_a_sentence_is_not_a_connector() -> None:
    assert connectors_in("Il part alors que la nuit tombe, mais personne ne le voit.") == []
    assert connectors_in("Or, selon la loi, rien ne bouge.") == ["or"]
    assert connectors_in("Orange est une ville.") == []


def test_the_example_has_its_relances() -> None:
    assert rhythm_problems(Script.model_validate(EXAMPLE)) == []


def test_a_script_without_any_relance_in_the_story_is_flagged() -> None:
    plain = {
        4: "Le roi est aussi le chef de l'Église d'Angleterre.",
    }
    problems = _generated(_script(plain))
    assert any("aucune relance" in problem for problem in problems)


def test_the_same_connector_twice_is_flagged_with_both_scenes() -> None:
    problems = _generated(_script({5: "Problème : l'Église refuse de remarier un divorcé."}))
    assert any(
        "« probleme » est déjà utilisé en scène 4" in problem and problem.startswith("scène 5") for problem in problems
    )


def test_varied_connectors_are_accepted() -> None:
    assert _generated(_script({5: "Sauf que l'Église refuse de remarier un divorcé."})) == []


def test_the_rhythm_only_blocks_scripts_written_by_claude() -> None:
    script = _script({4: "Le roi est aussi le chef de l'Église d'Angleterre."})
    assert validate_script(script, Settings()) == []  # a script edited by hand is never blocked
    generated = validate_script(script, Settings(), require_motion=True)
    assert any("aucune relance" in problem for problem in generated)


# ------------------------------------------------------------------ key words


def test_a_key_word_must_be_written_in_the_scene() -> None:
    problems = emphasis_problems(_script(emphasis={0: "couronne"}))
    assert problems == ["scène 0 : le mot clé « couronne » n'est pas dans le texte de la scène"]


def test_a_key_word_is_compared_without_case_accent_or_punctuation() -> None:
    assert emphasis_problems(_script(emphasis={1: "angleterre", 11: "ELISABETH"})) == []


def test_a_key_word_is_three_words_at_most() -> None:
    problems = emphasis_problems(
        _script({1: "Angleterre, janvier 1936. Edward VIII devient roi."}, {1: "janvier 1936 Edward VIII"})
    )
    assert problems == ["scène 1 : le mot clé fait 4 mots, 3 au plus"]


def test_a_key_word_in_nearly_every_scene_is_flagged() -> None:
    script = _script()
    for scene in script.scenes:
        scene.emphasis = scene.text.split()[0].strip(".,:…")
    problems = emphasis_problems(script)
    assert problems and "une scène sur trois" in problems[-1]


def test_a_scene_without_key_word_is_fine() -> None:
    assert emphasis_problems(_script()) == []


def test_the_key_word_is_asked_of_claude_in_the_schema() -> None:
    field = Scene.model_json_schema()["properties"]["emphasis"]
    assert "Recopié exactement comme dans `text`" in field["description"]
    assert "Un mot (ou un groupe de 3 mots au plus)" in field["description"]


# ------------------------------------------------------------------ prompts


def test_the_prompt_asks_for_relances_connectors_open_loop_and_key_words() -> None:
    assert "toutes les 3 ou 4 scènes" in PROMPT
    assert "Jamais dans le hook" in PROMPT
    assert "au plus UNE question de relance" in PROMPT
    assert "Un mot de relance dit toujours vrai" in PROMPT
    assert "Il signe l'accord. Pourtant, il part." in PROMPT
    assert "une seule par vidéo" in PROMPT
    assert "comptent dans la limite de mots" in PROMPT
    assert "`emphasis`" in PROMPT and "environ une scène sur trois" in PROMPT


def test_the_reviewer_flags_connectors_that_oppose_nothing() -> None:
    assert "missing_link" in SYSTEM and "« Pourtant » ne s'oppose à rien" in SYSTEM


# ------------------------------------------------------------------ generation loop


class _LLM:
    def __init__(self, answers: list[Script]) -> None:
        self.answers = answers
        self.prompts: list[str] = []

    def parse(self, system: str, content: Any, schema: Any, **kwargs: Any) -> Script:
        self.prompts.append(content if isinstance(content, str) else json.dumps(content, default=str))
        return self.answers.pop(0)


def _with_motion(script: Script) -> Script:
    for scene in script.scenes:
        scene.shot.motion = "The king lifts his pen, holds it still, and his eyes close slowly."
    return script


def test_the_generator_asks_again_when_the_relances_are_missing(tmp_path: Path) -> None:
    bad = _with_motion(_script({4: "Le roi est aussi le chef de l'Église d'Angleterre."}))
    good = _with_motion(_script())
    llm = _LLM([bad, good])
    settings = Settings()
    settings.review.enabled = False
    settings.project.style_pass = False
    ScriptGenerator(settings, llm=llm).generate("Edward VIII", tmp_path / "script.json")  # type: ignore[arg-type]
    assert len(llm.prompts) == 2
    assert "aucune relance" in llm.prompts[1]


# ------------------------------------------------------------------ peak and end (#113)


def _with_camera(index: int, camera: str) -> Script:
    data = copy.deepcopy(EXAMPLE)
    data["scenes"][index]["shot"]["camera"] = camera
    return Script.model_validate(data)


def test_the_example_respects_the_peak_end_rule() -> None:
    script = Script.model_validate(EXAMPLE)
    assert [s.beat for s in script.scenes].count("payoff") <= PAYOFF_MAX_SCENES
    assert peak_end_problems(script) == []
    assert rhythm_problems(script) == []


def test_a_crash_zoom_is_allowed_on_the_turn_and_the_hook() -> None:
    assert peak_end_problems(_with_camera(0, "crash_zoom")) == []  # hook
    assert peak_end_problems(_with_camera(8, "crash_zoom")) == []  # turn


def test_a_crash_zoom_outside_the_hook_and_the_turn_is_flagged() -> None:
    for index, beat in ((2, "context"), (5, "stakes"), (12, "payoff")):
        problems = peak_end_problems(_with_camera(index, "crash_zoom"))
        assert len(problems) == 1 and f"scène {index}" in problems[0] and beat in problems[0]
    assert any("scène 5" in p for p in rhythm_problems(_with_camera(5, "crash_zoom")))


def test_a_payoff_that_drags_is_flagged() -> None:
    data = copy.deepcopy(EXAMPLE)
    for scene in data["scenes"][10:]:
        scene["beat"] = "payoff"
    problems = peak_end_problems(Script.model_validate(data))
    assert len(problems) == 1 and "s'étire sur 3 scènes" in problems[0]


def test_a_scene_after_the_payoff_is_already_refused_by_the_beat_order() -> None:
    data = copy.deepcopy(EXAMPLE)
    extra = copy.deepcopy(data["scenes"][9])
    extra["beat"] = "turn"
    data["scenes"].append(extra)
    problems = validate_script(Script.model_validate(data), Settings())
    assert any("revient en arrière" in p for p in problems) and any("dernière scène" in p for p in problems)


def test_the_peak_end_rule_only_blocks_scripts_written_by_claude() -> None:
    script = _with_camera(5, "crash_zoom")
    assert not any("crash_zoom" in p for p in validate_script(script, Settings()))  # a hand edit is never blocked
    assert any("crash_zoom" in p for p in validate_script(script, Settings(), require_motion=True))


def test_the_prompt_reserves_the_peak_to_the_turn() -> None:
    assert "réservé à la scène `turn`" in PROMPT and "La dernière phrase est la plus marquante" in PROMPT


# ------------------------------------------------------------------ the key word on the essential (#108)


def test_the_shipped_example_puts_a_key_word_on_every_essential() -> None:
    script = Script.model_validate(EXAMPLE)
    assert essential_emphasis_problems(script) == []
    chosen = sum(1 for scene in script.scenes if (scene.emphasis or "").strip())
    assert chosen <= EMPHASIS_MAX_SHARE * len(script.scenes), "the maximum share of key words is still respected"


def test_an_essential_without_any_key_word_is_flagged_with_its_scenes() -> None:
    script = Script.model_validate(EXAMPLE)
    for index in script.essentials[3].scenes:  # « Le gouvernement refuse ce mariage » (scene 6)
        script.scenes[index].emphasis = None
    problems = essential_emphasis_problems(script)
    assert len(problems) == 1
    assert "l'information 4" in problems[0] and "scènes 6" in problems[0] and "mot clé" in problems[0]
    assert problems[0] in rhythm_problems(script), "reported for a script written by Claude"


def test_one_key_word_among_the_scenes_of_an_essential_is_enough() -> None:
    script = Script.model_validate(EXAMPLE)
    first = script.essentials[0]  # scenes 0 and 8
    script.scenes[first.scenes[0]].emphasis = None
    assert essential_emphasis_problems(script) == []


def test_essentials_pointing_to_missing_scenes_are_left_to_the_essentials_check() -> None:
    script = Script.model_validate(EXAMPLE)
    script.essentials[0].scenes = [99]
    assert essential_emphasis_problems(script) == []


def test_the_prompt_asks_for_the_key_word_on_the_essential() -> None:
    assert "au moins une des scènes qui la disent met en `emphasis`" in PROMPT


# ------------------------------------------------------------------ no sequel (ticket #100)


def test_a_sequel_in_a_scene_is_flagged() -> None:
    script = _script({9: "Il disparaît. Partie 2 demain."})
    assert any("scène 9" in p and "partie 2" in p for p in sequel_problems(script))
    assert any("annonce une suite" in p for p in rhythm_problems(script))


def test_the_usual_ways_to_announce_a_sequel_are_found() -> None:
    for phrase in (
        "Suite au prochain épisode.",
        "À suivre…",
        "Abonne-toi pour la suite !",
        "Rendez-vous dans la prochaine vidéo.",
        "PARTIE DEUX bientôt.",
    ):
        assert sequel_problems(_script({9: phrase})), phrase


def test_an_innocent_sentence_is_not_a_sequel() -> None:
    for phrase in (
        "Il entre dans la partie haute de la ville.",
        "La suite du convoi arrive.",
        "Il a suivi la rivière.",
    ):
        assert sequel_problems(_script({9: phrase})) == [], phrase


def test_the_title_and_description_cannot_announce_a_sequel_either() -> None:
    data = copy.deepcopy(EXAMPLE)
    data["title"] = "Il a disparu (partie 2) 😨"
    problems = sequel_problems(Script.model_validate(data))
    assert problems and problems[0].startswith("le titre")


def test_a_sequel_never_blocks_a_script_edited_by_hand() -> None:
    data = copy.deepcopy(EXAMPLE)
    data["scenes"][9]["text"] = "Il disparaît. À suivre."
    script = Script.model_validate(data)
    assert not any("annonce une suite" in p for p in validate_script(script, Settings(), require_motion=False))
    assert any("annonce une suite" in p for p in validate_script(script, Settings(), require_motion=True))


def test_the_prompt_forbids_sequels_and_unsupported_promises() -> None:
    assert "Honnêteté de l'accroche et du titre" in PROMPT
    assert "partie 2" in PROMPT and "selon la légende" in PROMPT
