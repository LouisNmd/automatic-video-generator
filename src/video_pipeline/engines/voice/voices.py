"""Show the voices of the ElevenLabs library and try one on a sample (the library is read by the connector)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...core.config import Settings
from ...core.delivery import known
from ...core.hashing import sha256_text
from .voice_generator import VoiceGenerator, compose_take, expressive_model

SAMPLE = (
    "Ce roi a tout quitté par amour. Et ce n'était pas la guerre qui l'a fait tomber. "
    "Janvier 1936 : Edward VIII devient roi d'Angleterre… Mais il aime Wallis Simpson."
)


def format_voice(n: int, voice: dict[str, Any]) -> str:
    labels = [voice.get(k) for k in ("accent", "age", "descriptive", "use_case")]
    details = ", ".join(str(label).replace("_", " ") for label in labels if label)
    description = " ".join(str(voice.get("description") or "").split())[:140]
    lines = [f"{n}. {voice.get('name', '?')} ({details})"]
    if description:
        lines.append(f"   {description}")
    if voice.get("free_users_allowed") is False:
        lines.append("   réservée aux offres payantes")
    lines.append(f"   écouter : {voice.get('preview_url', '')}")
    lines.append(f"   ajouter : video-gen voices --add {voice.get('public_owner_id')} {voice.get('voice_id')}")
    return "\n".join(lines)


def samples_dir(settings: Settings) -> Path:
    """Where voice samples are written (``output/voix``, next to the runs; not a run itself)."""
    return settings.output_dir / "voix"


def sample_text(settings: Settings, text: str, delivery: str | None = None) -> str:
    """What is sent to read one sample."""
    generator = VoiceGenerator(settings)
    played = [known(delivery)] if expressive_model(settings.voice.elevenlabs_model) else None
    return compose_take([text], generator.direction, deliveries=played)


def sample_path(settings: Settings, voice_id: str, output_dir: Path, text: str) -> Path:
    """One file per content: the same sentence, voice and settings are never paid twice."""
    key = sha256_text(json.dumps([voice_id, settings.voice.model_dump(), text], ensure_ascii=False, sort_keys=True))
    return output_dir / f"voix_{voice_id}_{settings.voice.elevenlabs_model}_{key[:10]}.mp3"


def voice_sample(
    settings: Settings, voice_id: str, output_dir: Path, text: str = SAMPLE, delivery: str | None = None
) -> Path:
    """Read ``text`` with ``voice_id`` and the current voice settings; a sample already paid is returned as it is."""
    sent = sample_text(settings, text, delivery)
    path = sample_path(settings, voice_id, output_dir, sent)
    if path.is_file():
        return path
    audio, _ = VoiceGenerator(settings).synthesize(sent, voice_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    (output_dir / f"{path.stem}.json").write_text(
        json.dumps({"voice_id": voice_id, "voice": settings.voice.model_dump()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
