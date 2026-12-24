"""The prompts of ``prompts/``, as they are sent to the model."""

from __future__ import annotations

from .config import resource_path

PROMPT_COMMENT = ";;"
#: Texts that several prompts share: ``{name}`` in a prompt is replaced by ``prompts/name.txt``.
SHARED = ("hook_rules", "image_rules")


def strip_prompt_comments(text: str) -> str:
    """Remove the lines that start with ``;;``: the sources of the rules (``docs/attention-sources.md``) are written
    next to each rule in the prompt file, and never sent to the model."""
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(PROMPT_COMMENT))


def include_shared(text: str) -> str:
    """``text`` with the shared texts it asks for (#434, #442), so that two prompts never drift apart."""
    for name in SHARED:
        if f"{{{name}}}" in text:
            shared = resource_path(f"prompts/{name}.txt").read_text(encoding="utf-8").rstrip("\n")
            text = text.replace(f"{{{name}}}", shared)
    return text


def load_system_prompt(name: str) -> str:
    """A prompt of ``prompts/``: without its comments, with what it shares with others."""
    return strip_prompt_comments(include_shared(resource_path(f"prompts/{name}").read_text(encoding="utf-8")))
