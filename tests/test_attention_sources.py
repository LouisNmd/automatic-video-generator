"""The register of attention sources (ticket #99): every rule has a source, the model sees the same prompt."""

from __future__ import annotations

import re
from pathlib import Path

from video_pipeline.core.config import Settings
from video_pipeline.core.prompt_files import strip_prompt_comments
from video_pipeline.engines.script.script_generator import ScriptGenerator

REGISTRY = Path("docs/attention-sources.md").read_text(encoding="utf-8")
PROMPT = Path("prompts/script_system.txt").read_text(encoding="utf-8")
IMAGE_RULES = Path("prompts/image_rules.txt").read_text(encoding="utf-8")
HOOK_RULES = Path("prompts/hook_rules.txt").read_text(encoding="utf-8")
SETTINGS = Path("config/settings.yaml").read_text(encoding="utf-8")
ROWS = set(re.findall(r"^\| (R\d+) \|", REGISTRY, flags=re.M))


def test_the_prompt_sent_to_claude_has_no_source_comment() -> None:
    settings = Settings()
    sent = ScriptGenerator(settings, llm=object())._load_system_prompt()  # type: ignore[arg-type]
    assert ";;" not in sent and "[R" not in sent
    whole = PROMPT.replace("{image_rules}", IMAGE_RULES.rstrip("\n")).replace("{hook_rules}", HOOK_RULES.rstrip("\n"))
    kept = "\n".join(line for line in whole.split("\n") if not line.startswith(";;"))
    kept = kept.replace("{max_hook_words}", str(settings.project.max_hook_words))
    assert sent == kept.replace("{max_key_words}", str(settings.project.max_key_words))


def test_the_comments_only_remove_whole_lines() -> None:
    assert strip_prompt_comments("a\n;; [R1] source\nb\n  ;; c\nd") == "a\nb\nd"
    assert strip_prompt_comments("sans commentaire\nni renvoi") == "sans commentaire\nni renvoi"


def test_every_reference_of_the_prompt_and_settings_exists_in_the_registry() -> None:
    cited = set(re.findall(r"\[R(\d+)", PROMPT + IMAGE_RULES + SETTINGS))
    assert cited, "the rules must cite the registry"
    for number in cited:
        assert f"R{number}" in ROWS, f"R{number} n'est pas dans docs/attention-sources.md"


def test_every_registry_row_has_a_level_and_a_source() -> None:
    rows = [line for line in REGISTRY.splitlines() if re.match(r"^\| R\d+ \|", line)]
    assert len(rows) == len(ROWS) >= 11
    for row in rows:
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert len(cells) == 5 and all(cells), row
        assert cells[2] in {"A", "B", "C", "A/B", "Théorie + B", "Hypothèse", "Norme"}


def test_no_unsourced_attention_figure_in_the_prompts() -> None:
    for text in (PROMPT, Path("prompts/motion_system.txt").read_text(encoding="utf-8")):
        lowered = text.lower()
        assert "poisson" not in lowered and "8 secondes" not in lowered and "huit secondes" not in lowered
