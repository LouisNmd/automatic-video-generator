"""Configuration loader for the video pipeline."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, Field


def _is_project(folder: Path) -> bool:
    return (folder / "config" / "settings.yaml").exists()


def find_project_root(cwd: Path | None = None) -> Path:
    """Repository root: VIDEO_GEN_ROOT, else the folder holding this code (editable install),
    else the current folder or one of its parents (package installed elsewhere)."""
    if os.getenv("VIDEO_GEN_ROOT"):
        return Path(os.environ["VIDEO_GEN_ROOT"]).expanduser()
    code_root = Path(__file__).resolve().parents[2]
    if _is_project(code_root):
        return code_root
    cwd = cwd or Path.cwd()
    return next((folder for folder in (cwd, *cwd.parents) if _is_project(folder)), code_root)


PROJECT_ROOT = find_project_root()
#: ``.env`` file actually read by :func:`load_settings` (None if none was found).
ENV_FILE: Path | None = None


def find_env_file(root: Path, cwd: Path | None = None) -> Path | None:
    """``.env`` of the project root, else of the current folder or one of its parents."""
    cwd = cwd or Path.cwd()
    return next((folder / ".env" for folder in (root, cwd, *cwd.parents) if (folder / ".env").is_file()), None)


def load_env_file(path: Path | None) -> None:
    """Put the values of ``path`` in the environment.

    A variable already set in the terminal wins, unless it is empty: an empty
    ``export ELEVENLABS_API_KEY=`` must not hide the key written in ``.env``.
    """
    if path is None:
        return
    for key, value in dotenv_values(path).items():
        if value and not os.environ.get(key, "").strip():
            os.environ[key] = value


def missing_setting(name: str) -> str:
    """Error message for a required variable that is not set, saying which ``.env`` was read."""
    if ENV_FILE is None:
        where = f"aucun fichier .env trouvé dans {PROJECT_ROOT} ni dans le dossier courant"
    else:
        where = f"absente ou vide dans {ENV_FILE}"
    return f"{name} manquant : {where} (vérifiez avec video-gen check)"


def project_path(path: str | Path) -> Path:
    """Resolve ``path`` against the project root unless it is already absolute."""
    path = Path(path).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def _env(name: str, default: str = "") -> Any:
    """Read an environment variable when the settings object is built (not at import)."""
    return Field(default_factory=lambda: os.getenv(name, default).strip())


def _env_bool(name: str, default: str) -> Any:
    return Field(default_factory=lambda: os.getenv(name, default).strip().lower() in ("1", "true", "yes"))


def _env_path(name: str, default: str) -> Any:
    return Field(default_factory=lambda: Path(os.getenv(name, default)))


class ProjectConfig(BaseModel):
    name: str = "Faits Historiques Insolites"
    language: str = "fr"
    target_duration_seconds: list[int] = Field(default_factory=lambda: [35, 50])
    #: Allowed number of scenes [min, max].
    scene_count: list[int] = Field(default_factory=lambda: [10, 16])
    #: Speaking rate used to estimate the duration of a script before voicing it.
    words_per_second: float = 2.9
    #: A new image every few seconds keeps the viewer's attention: a scene is one short sentence or two.
    max_scene_words: int = 18
    #: The hook (first scene) must land in about 3 seconds.
    max_hook_words: int = 12
    aspect_ratio: str = "9:16"


class LLMConfig(BaseModel):
    model: str = "claude-sonnet-5-5"
    suggest_model: str = "claude-haiku-5-5"
    max_tokens: int = 16000


class FactCheckConfig(BaseModel):
    enabled: bool = True
    model: str = "claude-sonnet-5-5"
    #: Maximum number of web searches per script ($10 per 1,000 searches).
    max_searches: int = 8
    #: Stop before voicing the script when a claim is judged false.
    block_on_false: bool = True


class VoiceConfig(BaseModel):
    fallback_voice: str = "fr-FR-HenriNeural"
    #: Eleven v4: the most natural and expressive ElevenLabs model (September 2026).
    elevenlabs_model: str = "eleven_v4"
    #: ISO 639-1 code sent to the model (French pronunciation, numbers read in French).
    language: str = "fr"
    #: Delivery direction (audio tag) for Eleven v3/v4, placed before the text, never read aloud.
    direction: str = "[Captivating storyteller, warm and conversational, natural lively pace]"
    #: Silence between two scenes, edge-tts only (ElevenLabs reads the script in one take).
    scene_pause: float = 0.08
    #: Speaking speed (1.0 = normal, 0.7 to 1.2). Eleven v3/v4 have no speed setting:
    #: the take is then sped up with ffmpeg, pitch preserved.
    speed: float = 1.0
    #: Lower = more expressive and varied, higher = steadier (and flatter).
    stability: float = 0.4
    similarity_boost: float = 0.75


class AIImageConfig(BaseModel):
    """Last resort when no archive matches a scene (Gemini API, ~0.07 $ per image)."""

    enabled: bool = True
    model: str = "gemini-3.1-flash-image"
    #: Burnt into the image so viewers know it is not an archive. Empty = no label.
    label: str = "Illustration générée par IA"


class VisualsConfig(BaseModel):
    #: Archive sources, searched together for every scene.
    sources: list[str] = Field(
        default_factory=lambda: ["wikipedia", "commons", "loc", "europeana", "met", "smithsonian"]
    )
    #: Wikipedia editions whose article images are used (``visual.entities``).
    wikipedia_languages: list[str] = Field(default_factory=lambda: ["en", "fr"])
    #: Europeana partners left out. The BnF (Gallica) charges a licence for any commercial use,
    #: monetised videos included, even for public-domain documents.
    europeana_excluded_providers: list[str] = Field(default_factory=lambda: ["Bibliothèque nationale de France"])
    #: Candidates shown to the judge for each scene.
    max_candidates: int = 10
    #: Claude looks at the candidates and scores how well each one matches what is said.
    judge: bool = True
    judge_model: str = "claude-haiku-5-5"
    #: Score out of 10 below which an image is not used as is.
    min_score: int = 6
    #: When nothing matches, an image of a scene at most this far away may be reused, cropped differently.
    reuse_window: int = 3
    ai: AIImageConfig = Field(default_factory=AIImageConfig)
    #: Minimum size (longest side, px) preferred when choosing an image.
    min_width: int = 720
    #: "auto": landscape images are shown whole over a blurred copy of
    #: themselves, portrait ones fill the screen; "cover": always fill
    #: (crops landscape images heavily); "blur": always show whole.
    fit: str = "auto"
    #: In "auto" mode, images wider than this width/height ratio are not cropped.
    blur_above_ratio: float = 0.8


class CaptionsConfig(BaseModel):
    font: str = "Montserrat"
    font_size: int = 90
    #: Folder with the .ttf/.otf files of ``font`` (avoids relying on installed fonts).
    fonts_dir: str = "assets/fonts"
    highlight_color: str = "&H00FFFF&"
    highlight_scale: int = 115
    outline: int = 6
    #: Distance from the bottom edge; keeps captions above the platforms' buttons.
    margin_v: int = 650
    words_per_group: int = 2
    max_chars_per_group: int = 16


class AssemblerConfig(BaseModel):
    ken_burns: bool = True
    #: Extra zoom reached at the end of a scene (0.18 = 18 %; short scenes need a visible motion).
    ken_burns_zoom: float = 0.18
    #: Optional background music, looped if shorter than the video.
    music_path: str = "assets/music/background.mp3"
    music_volume: float = 0.15
    voice_volume: float = 1.0
    fps: int = 30
    resolution: str = "1080x1920"

    @property
    def size(self) -> tuple[int, int]:
        """Return (width, height) parsed from ``resolution``."""
        width, height = self.resolution.lower().split("x")
        return int(width), int(height)


class YouTubeConfig(BaseModel):
    #: OAuth client of type "Desktop app" downloaded from Google Cloud Console.
    client_secrets: str = "secrets/youtube_client_secret.json"
    #: "private" until the API project has passed YouTube's audit (see README).
    privacy: str = "private"
    category_id: str = "27"  # Education
    #: Declares altered or synthetic content (AI voice-over).
    contains_synthetic_media: bool = True


class TikTokConfig(BaseModel):
    #: Port of the local redirect URI http://localhost:<port>/callback/ (to register in the TikTok app).
    redirect_port: int = 3455


class InstagramConfig(BaseModel):
    api_version: str = "v26.0"
    share_to_feed: bool = True


class PublishConfig(BaseModel):
    platforms: list[str] = Field(default_factory=lambda: ["youtube", "tiktok", "instagram"])
    #: OAuth tokens are stored here (git-ignored).
    secrets_dir: str = "secrets"
    youtube: YouTubeConfig = Field(default_factory=YouTubeConfig)
    tiktok: TikTokConfig = Field(default_factory=TikTokConfig)
    instagram: InstagramConfig = Field(default_factory=InstagramConfig)


class Settings(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    factcheck: FactCheckConfig = Field(default_factory=FactCheckConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    visuals: VisualsConfig = Field(default_factory=VisualsConfig)
    captions: CaptionsConfig = Field(default_factory=CaptionsConfig)
    assembler: AssemblerConfig = Field(default_factory=AssemblerConfig)
    publish: PublishConfig = Field(default_factory=PublishConfig)

    # From environment (read when Settings() is instantiated)
    anthropic_api_key: str = _env("ANTHROPIC_API_KEY")
    elevenlabs_api_key: str = _env("ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = _env("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    use_elevenlabs: bool = _env_bool("USE_ELEVENLABS", "true")
    europeana_api_key: str = _env("EUROPEANA_API_KEY")
    smithsonian_api_key: str = _env("SMITHSONIAN_API_KEY")
    gemini_api_key: str = _env("GEMINI_API_KEY")
    tiktok_client_key: str = _env("TIKTOK_CLIENT_KEY")
    tiktok_client_secret: str = _env("TIKTOK_CLIENT_SECRET")
    instagram_user_id: str = _env("INSTAGRAM_USER_ID")
    instagram_access_token: str = _env("INSTAGRAM_ACCESS_TOKEN")
    output_dir: Path = _env_path("OUTPUT_DIR", "output")
    temp_dir: Path = _env_path("TEMP_DIR", "temp")
    log_level: str = _env("LOG_LEVEL", "INFO")


def load_settings(config_path: str | Path = "config/settings.yaml") -> Settings:
    """Load settings from ``.env``, environment variables and the YAML file.

    Relative paths (config, .env, output, assets) are resolved against the
    project root, so commands work from any directory.
    """
    global ENV_FILE
    ENV_FILE = find_env_file(PROJECT_ROOT)
    load_env_file(ENV_FILE)
    path = project_path(config_path)
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    settings = Settings(**data)
    settings.output_dir = project_path(settings.output_dir)
    settings.temp_dir = project_path(settings.temp_dir)
    return settings
