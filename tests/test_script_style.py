"""The narrator's pen (#359): what Claude is asked."""

from __future__ import annotations

from video_pipeline.script_generator import ScriptGenerator


def test_the_prompt_asks_for_a_story_and_no_longer_encourages_labels() -> None:
    sent = ScriptGenerator._load_system_prompt()
    assert sent.index("Plume (la voix du narrateur)") < sent.index("Rythme :")
    before, _, rest = sent.partition("Plume (la voix du narrateur)")
    outside = before + rest[rest.index("Rythme :") :]
    assert not any(label in outside for label in ("Problème :", "Résultat :", "tout bascule"))
    assert "exactitude, clarté, plume, rythme" in sent
    assert "Cavendish" not in sent and "Anticythère" not in sent  # test subjects
