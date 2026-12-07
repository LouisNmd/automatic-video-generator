"""Configuration loader for the video pipeline."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()


class ProjectConfig(BaseModel):
    name: str = "Faits Historiques Insolites"
    language: str = "fr"
    target_duration_seconds: list[int] = Field(default_factory=lambda: [45, 60])
    aspect_ratio: str = "9:16"


class LLMConfig(BaseModel):
    temperature: float = 0.7
    max_tokens: int = 2000


class VoiceConfig(BaseModel):
    fallback_voice: str = "fr-FR-HenriNeural"
    stability: float = 0.5
    similarity_boost: float = 0.75


class VisualsConfig(BaseModel):
    per_scene: int = 1
    preferred_orientation: str = "portrait"
    min_width: int = 720


class CaptionsConfig(BaseModel):
    style: str = "kinetic_meme"
    font: str = "Montserrat"
    font_size: int = 72
    highlight_color: str = "&H00FFFF&"


class AssemblerConfig(BaseModel):
    ken_burns: bool = True
    music_volume: float = 0.15
    voice_volume: float = 1.0
    fps: int = 30
    resolution: str = "1080x1920"


class Settings(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    visuals: VisualsConfig = Field(default_factory=VisualsConfig)
    captions: CaptionsConfig = Field(default_factory=CaptionsConfig)
    assembler: AssemblerConfig = Field(default_factory=AssemblerConfig)

    # From environment
    llm_provider: str = os.getenv("LLM_PROVIDER", "groq")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "llama-3.1-70b-versatile")
    elevenlabs_api_key: str = os.getenv("ELEVENLABS_API_KEY", "")
    elevenlabs_voice_id: str = os.getenv("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    use_elevenlabs: bool = os.getenv("USE_ELEVENLABS", "false").lower() == "true"
    pexels_api_key: str = os.getenv("PEXELS_API_KEY", "")
    output_dir: Path = Path(os.getenv("OUTPUT_DIR", "output"))
    temp_dir: Path = Path(os.getenv("TEMP_DIR", "temp"))


def load_settings(config_path: str | Path = "config/settings.yaml") -> Settings:
    """Load settings from YAML and environment variables."""
    path = Path(config_path)
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    return Settings(**data)
