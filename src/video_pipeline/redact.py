"""Remove secrets and personal paths from a text meant to be pasted in a public ticket (#264).

Applied to the **final** text of a bug report, never section by section: nothing added later can slip through.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

__all__ = ["MASK", "redact"]

MASK = "[clé masquée]"
#: A shorter value could be a word of the report: keys are much longer.
_MIN_SECRET = 8
_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"\bsk[-_][A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]+"),
    re.compile(r"\b[0-9a-fA-F]{32,}\b"),
    re.compile(r"\bya29\.[A-Za-z0-9_\-]+"),
)
#: ``x-api-key: …``, ``Authorization=…``, ``api_key=…``, ``token=…`` : the name stays, the value goes.
_NAMED = re.compile(
    r"(?i)((?:x-goog-api-key|xi-api-key|x-api-key|authorization|api[_-]?key|access_token|refresh_token|token|secret)"
    r"[\"']?\s*[:=]\s*[\"']?)(?!\[)([^\s\"',}&]+)"
)
#: A long token mixing capitals, small letters and digits (a run folder slug has no capital).
_LONG = re.compile(r"[A-Za-z0-9+_\-]{32,}={0,2}")


def _long_token(match: re.Match[str]) -> str:
    value = match.group()
    mixed = any(c.islower() for c in value) and any(c.isupper() for c in value) and any(c.isdigit() for c in value)
    return MASK if mixed else value


def redact(text: str, secrets: Iterable[str] = (), workdir: Path | None = None, home: Path | None = None) -> str:
    """``text`` without any key known (``secrets``) or looking like one, and without the folders of this computer."""
    for secret in sorted({s.strip() for s in secrets if s}, key=len, reverse=True):
        if len(secret) >= _MIN_SECRET:
            text = text.replace(secret, MASK)
    if workdir is not None:
        for folder in {str(workdir), str(workdir.resolve())}:
            if len(folder) > 1:
                text = text.replace(folder, "<dossier de travail>")
    home = home or Path.home()
    if len(str(home)) > 1:
        text = text.replace(str(home), "~")
    text = re.sub(r"/Users/[^/\n\"':]+", "/Users/<nom>", text)
    text = re.sub(r"/home/[^/\n\"':]+", "/home/<nom>", text)
    for pattern in _PATTERNS:
        text = pattern.sub(MASK, text)
    text = _NAMED.sub(lambda m: m.group(1) + MASK, text)
    return _LONG.sub(_long_token, text)
