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


#: Drawing style shared by every image (from the "Cartoon History" format). Keep it the same from one
#: video to the next: a page is a style people recognise.
CARTOON_STYLE = (
    "Hand-drawn 2D cel animation still, cinematic film frame. Bold, slightly uneven black ink outlines; angular, "
    "expressive character design with long noses, heavy brows and exaggerated hands; crosshatch ink-line shading "
    "on faces and clothes; flat painted backgrounds with soft gradients; dramatic lighting such as low sun, rim "
    "light or firelight; high contrast. Looks like a premium animated film, not a 3D render, not a photograph."
)


class VisualsConfig(BaseModel):
    """Hand-drawn key frames, one per scene (Gemini, ~0.07 $ per image at 1K)."""

    #: Gemini image model. gemini-3.1-flash-image and gemini-nano-banana-2.1 keep up to 4 characters
    #: consistent from reference images.
    model: str = "gemini-3.1-flash-image"
    #: "1K", "2K" or "4K" (uppercase K). 1K is enough for a first frame animated in 1080p.
    image_size: str = "1K"
    style: str = CARTOON_STYLE
    #: Burnt into every image when not empty. The caption already says the images are generated.
    label: str = ""
    #: Images generated at the same time.
    max_workers: int = 4
    #: "auto": landscape images are shown whole over a blurred copy of
    #: themselves, portrait ones fill the screen; "cover": always fill; "blur": always show whole.
    fit: str = "auto"
    #: In "auto" mode, images wider than this width/height ratio are not cropped.
    blur_above_ratio: float = 0.8


class SandAIConfig(BaseModel):
    """Sand AI, the maker of MAGI-2 (``SAND_API_KEY``). Top-ups were not open yet in December 2026."""

    #: Sand AI's Ark-compatible API: the only one of its APIs that takes an image as the first frame.
    base_url: str = "https://api.sand.ai/compatible/ark/api/v3"
    #: None: the model's default. False keeps the shot closer to what the script describes.
    enhance_prompt: bool | None = False
    #: The API allows 20 creations and 20 reads a minute.
    requests_per_minute: float = 18


class WaveSpeedConfig(BaseModel):
    """WaveSpeedAI, a reseller serving the same MAGI-2 at the same price (``WAVESPEED_API_KEY``)."""

    base_url: str = "https://api.wavespeed.ai/api/v3"
    #: Image-to-video endpoint of the model (must match ``clips.model``).
    model_path: str = "sand-ai/magi-2/image-to-video"
    #: Clip creations a minute. A new account ("Bronze") is allowed 5 a minute and 2 running at once;
    #: a top-up raises both. The third clip waits in WaveSpeed's queue, it is not refused.
    requests_per_minute: float = 5


class ClipsConfig(BaseModel):
    """Animated clips: each key frame becomes the first frame of a short clip (MAGI-2, 0.08 $ per second)."""

    #: False: the key frames are shown as stills with a Ken Burns effect (no cost).
    enabled: bool = True
    #: "wavespeed" (WaveSpeedAI) or "sandai" (Sand AI directly). Same model, same price.
    provider: str = "wavespeed"
    #: Name of the model, used in the credits and in the cache key of the clips.
    model: str = "magi-2"
    sandai: SandAIConfig = Field(default_factory=SandAIConfig)
    wavespeed: WaveSpeedConfig = Field(default_factory=WaveSpeedConfig)
    #: Durations accepted by the model, in whole seconds.
    min_duration: int = 4
    max_duration: int = 30
    #: Seconds added to a scene before rounding up the clip length (room for the cut).
    margin: float = 0.3
    #: A clip shorter than its scene is slowed down to this speed at most (0.8 = 80 %), then its last frame is held.
    min_speed: float = 0.8
    #: Clips generated at the same time (Sand AI allows 5 per organisation by default).
    max_workers: int = 4
    #: Seconds between two status checks of one clip.
    poll_interval: float = 10.0
    #: Minutes to wait for one clip before giving up (the task keeps running; resume picks it up).
    timeout_minutes: float = 20.0
    #: Price per second, for the cost shown before generating (USD).
    price_per_second: float = 0.08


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
    clips: ClipsConfig = Field(default_factory=ClipsConfig)
    captions: CaptionsConfig = Field(default_factory=CaptionsConfig)
    assembler: AssemblerConfig = Field(default_factory=AssemblerConfig)
    publish: PublishConfig = Field(default_factory=PublishConfig)

    # From environment (read when Settings() is instantiated)
    anthropic_api_key: str = _env("ANTHROPIC_API_KEY")
    elevenlabs_api_key: str = _env("ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = _env("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    use_elevenlabs: bool = _env_bool("USE_ELEVENLABS", "true")
    gemini_api_key: str = _env("GEMINI_API_KEY")
    sand_api_key: str = _env("SAND_API_KEY")
    wavespeed_api_key: str = _env("WAVESPEED_API_KEY")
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
