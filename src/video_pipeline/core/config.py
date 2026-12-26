"""Configuration loader for the video pipeline.

Two kinds of files are kept apart, so the engine can run from the repository
(CLI) as well as from the packaged Mac app:

- **resources**, shipped with the code and read-only in the app: prompts,
  fonts, default settings (:func:`resource_path`);
- **data**, the user's working folder: runs, logs, music, OAuth tokens
  (:func:`data_path`).

From the repository both are the repository root, so nothing changes for the
CLI. Every location is computed when it is needed (functions, not constants
read at import), so the app can switch working folders.

**App mode** (``VIDEO_GEN_APP=1``, a frozen app, or ``--settings-json``):
settings come only from a JSON file written by the app and API keys only from
the process environment; ``.env`` and ``config/settings.yaml`` are never read.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from loguru import logger
from pydantic import BaseModel, Field, PrivateAttr, field_validator

from .files import check_absolute

SETTINGS_FILE = "config/settings.yaml"


def _is_project(folder: Path) -> bool:
    return (folder / "config" / "settings.yaml").exists()


def is_frozen() -> bool:
    """True inside the packaged app (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def app_mode() -> bool:
    """True when the engine is driven by the app: no ``.env`` nor ``settings.yaml`` is ever read."""
    return is_frozen() or os.getenv("VIDEO_GEN_APP", "").strip().lower() in ("1", "true", "yes")


def find_project_root(cwd: Path | None = None) -> Path:
    """Repository root: VIDEO_GEN_ROOT, else the folder holding this code (editable install),
    else the current folder or one of its parents (package installed elsewhere)."""
    if os.getenv("VIDEO_GEN_ROOT"):
        return Path(os.environ["VIDEO_GEN_ROOT"]).expanduser()
    code_root = Path(__file__).resolve().parents[3]
    if _is_project(code_root):
        return code_root
    cwd = cwd or Path.cwd()
    return next((folder for folder in (cwd, *cwd.parents) if _is_project(folder)), code_root)


def resource_root() -> Path:
    """Folder of the files shipped with the code (prompts, fonts, default settings).

    In the frozen app, PyInstaller unpacks them in ``sys._MEIPASS``
    (``Contents/Resources`` of the ``.app``); from the repository, the repository root.
    """
    bundled = getattr(sys, "_MEIPASS", None)
    if is_frozen() and bundled:
        return Path(bundled)
    return find_project_root()


def data_root() -> Path:
    """The user's working folder: ``VIDEO_GEN_DATA``, else ``VIDEO_GEN_ROOT``, else the repository root.

    The frozen app always sets ``VIDEO_GEN_DATA``; without it, it falls back
    to ``~/Documents/Video Generator`` rather than its own read-only bundle.
    """
    if os.getenv("VIDEO_GEN_DATA", "").strip():
        return Path(os.environ["VIDEO_GEN_DATA"].strip()).expanduser()
    if is_frozen() and not os.getenv("VIDEO_GEN_ROOT"):
        return Path.home() / "Documents" / "Video Generator"
    return find_project_root()


def resource_path(path: str | Path) -> Path:
    """Resolve ``path`` against :func:`resource_root` unless it is already absolute."""
    path = Path(path).expanduser()
    return path if path.is_absolute() else resource_root() / path


def data_path(path: str | Path) -> Path:
    """Resolve ``path`` against :func:`data_root` unless it is already absolute."""
    path = Path(path).expanduser()
    return path if path.is_absolute() else data_root() / path


#: ``.env`` file read by the last :func:`load_settings` call (None if none was found, or in app mode).
ENV_FILE: Path | None = None
#: Values this process put in the environment from ``.env`` (so a later reload can refresh them).
_LOADED_FROM_FILE: dict[str, str] = {}


def find_env_file(root: Path, cwd: Path | None = None, data: Path | None = None) -> Path | None:
    """``.env`` of the data folder, then of the project root, then of the current folder or one of its parents."""
    cwd = cwd or Path.cwd()
    folders = [*([data] if data is not None else []), root, cwd, *cwd.parents]
    return next((folder / ".env" for folder in folders if (folder / ".env").is_file()), None)


def load_env_file(path: Path | None) -> None:
    """Put the values of ``path`` in the environment.

    A variable already set in the terminal wins, unless it is empty: an empty
    ``export ELEVENLABS_API_KEY=`` must not hide the key written in ``.env``.
    A value this function set earlier is refreshed (or removed) on the next
    call, so editing ``.env`` takes effect without restarting the process.
    """
    values = {k: v for k, v in (dotenv_values(path) if path is not None else {}).items() if v}
    for key, previous in list(_LOADED_FROM_FILE.items()):
        if os.environ.get(key) == previous and key not in values:
            del os.environ[key]
            del _LOADED_FROM_FILE[key]
    for key, value in values.items():
        current = os.environ.get(key, "")
        if not current.strip() or current == _LOADED_FROM_FILE.get(key):
            os.environ[key] = value
            _LOADED_FROM_FILE[key] = value


def missing_setting(name: str) -> str:
    """Error message for a required variable that is not set, saying where it should be."""
    if app_mode():
        return f"{name} manquant : saisissez la clé dans Réglages › Clés API de l'application"
    if ENV_FILE is None:
        where = f"aucun fichier .env trouvé dans {data_root()} ni dans le dossier courant"
    else:
        where = f"absente ou vide dans {ENV_FILE}"
    return f"{name} manquant : {where} (vérifiez avec video-gen check)"


def _env(name: str, default: str = "") -> Any:
    """Read an environment variable when the settings object is built (not at import)."""
    return Field(default_factory=lambda: os.getenv(name, default).strip())


def _env_bool(name: str, default: str) -> Any:
    return Field(default_factory=lambda: os.getenv(name, default).strip().lower() in ("1", "true", "yes"))


def _env_path(name: str, default: str) -> Any:
    return Field(default_factory=lambda: Path(os.getenv(name, default)))


DEFAULT_WRITING_STYLE = (
    "Un ton naturel, vivant et idiomatique, comme on raconte à quelqu'un : des phrases reliées entre elles, de "
    "longueurs variées, jamais télégraphiques. N'explique pas les mots simples. Amène chaque information avant de "
    "t'en servir."
)
#: The default before #502 (« un peu littéraire », #359): a settings file that still holds it gets the new one.
FORMER_WRITING_STYLE = (
    "Un phrasé ample et conté, un peu littéraire, jamais saccadé : des phrases reliées entre elles, comme un conteur "
    "qui déroule son histoire. N'explique pas les mots simples. Amène chaque information avant de t'en servir."
)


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
    #: Key words of a whole video (``Scene.emphasis``): only the strongest moments (#376).
    max_key_words: int = Field(default=3, ge=0, le=20)
    #: The hook (first scene) must land in about 3 seconds.
    max_hook_words: int = 12
    aspect_ratio: str = "9:16"
    #: How the person wants the narrator to write (#369), used by every writing call. Empty = no wish of their own.
    writing_style: str = Field(default=DEFAULT_WRITING_STYLE, json_schema_extra={"x-multiline": True})
    #: A second call rewrites the style of a new script, never its facts.
    style_pass: bool = True

    @field_validator("writing_style", mode="before")
    @classmethod
    def _former_default(cls, value: object) -> object:
        """A style the person wrote is never touched; the former default, saved as it was, follows the new one."""
        return DEFAULT_WRITING_STYLE if value == FORMER_WRITING_STYLE else value

    @field_validator("writing_style")
    @classmethod
    def _style_short_enough(cls, value: str) -> str:
        if len(value) > 1000:
            raise ValueError("1000 caractères au plus")
        return value


class LLMConfig(BaseModel):
    model: str = "claude-sonnet-5-6"
    suggest_model: str = "claude-sonnet-5-6"
    #: How long Claude thinks (never sent to Haiku). ``high`` is what Sonnet 5.5 did by default (#453).
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    max_tokens: int = 16000
    # The script is the longest answer (cast, 8-15 scenes with shots and staging) and the model's adaptive thinking
    # counts in the same budget, so it has its own, much larger one. The call is streamed, so it may go up to the
    # model's own output limit (128,000 for Sonnet 5.6); a budget only caps the cost, unused tokens are not billed.
    # (It replaces ``script_max_tokens``, capped at 21,000 without streaming: an old key in settings.json is ignored.)
    script_max_output_tokens: int = 64000

    @field_validator("script_max_output_tokens")
    @classmethod
    def _script_budget_in_range(cls, value: int) -> int:
        if not 4000 <= value <= 128000:
            raise ValueError("doit être compris entre 4000 et 128000")
        return value


class FactCheckConfig(BaseModel):
    enabled: bool = True
    model: str = "claude-sonnet-5-6"
    #: Maximum number of web searches per script ($10 per 1,000 searches).
    max_searches: int = 8
    #: Stop before voicing the script when a claim is judged false.
    block_on_false: bool = True


class ReviewConfig(BaseModel):
    """The « naive viewer » reading of a script, right after it is written."""

    enabled: bool = True
    #: Not a weaker model than the author's: a weaker reader misses what the author got wrong.
    model: str = "claude-sonnet-5-6"


class ProofreadingConfig(BaseModel):
    """The spelling reading asked from the « Relire l'orthographe » button (#303)."""

    model: str = "claude-haiku-5-5"


class ArchiveConfig(BaseModel):
    """Archive pictures from Wikimedia Commons, always chosen by hand (#305)."""

    enabled: bool = False
    #: At most this many scenes of a video show one.
    max_per_video: int = Field(default=1, ge=1, le=3)
    #: Accepted licence families; anything else is refused.
    licenses: list[Literal["pd", "cc0", "cc-by", "cc-by-sa"]] = Field(default=["pd", "cc0", "cc-by", "cc-by-sa"])
    #: Small model that proposes search words.
    query_model: str = "claude-haiku-5-5"


class HookConfig(BaseModel):
    """The hook engine (#188): candidates, filters, a « viewer » judge, an « author » check, a ranking."""

    enabled: bool = True
    #: The reading model by default: a weaker judge lets a bland hook through.
    model: str = "claude-sonnet-5-6"
    #: How many candidates are written (at least 4 of the family « defies_sense » and 3 direct questions among them).
    candidates: int = 12


class TitleConfig(BaseModel):
    """The title engine (#425): pairs written, judged by a cold reader then by the author."""

    #: Judging a French phrase asks for more than the small model.
    model: str = "claude-sonnet-5-6"
    #: How many pairs are written by a search.
    candidates: int = Field(default=12, ge=3, le=20)


class MusicConfig(BaseModel):
    """Music generated with Eleven Music on the « Voix et sons » page (#153)."""

    #: ``music_v2_5`` (default), ``music_v2`` or ``music_v1`` as fallbacks.
    model: str = "music_v2_5"
    #: Length asked for a trial, in seconds (15 to 90: a video lasts 20 to 90 s and the montage loops a shorter music).
    default_seconds: int = Field(default=60, ge=15, le=90)


class PauseLevel(BaseModel):
    """The silence aimed at between two scenes (s): completed up to it, never shortened."""

    same_beat: float
    beat_change: float
    before_payoff: float


class PausesConfig(BaseModel):
    """Pauses added to the voice at the edit (#498, free). Values heard and accepted by the user."""

    #: Level of the new videos; an existing video keeps what it has.
    default: Literal["none", "light", "normal", "long"] = "normal"
    light: PauseLevel = Field(default_factory=lambda: PauseLevel(same_beat=0.75, beat_change=1.0, before_payoff=1.2))
    normal: PauseLevel = Field(default_factory=lambda: PauseLevel(same_beat=0.9, beat_change=1.3, before_payoff=1.5))
    long: PauseLevel = Field(default_factory=lambda: PauseLevel(same_beat=1.2, beat_change=1.7, before_payoff=2.0))

    def level(self, name: str | None) -> PauseLevel | None:
        """The values of ``name``; None for no pause."""
        return getattr(self, name) if name in ("light", "normal", "long") else None


class VoiceConfig(BaseModel):
    fallback_voice: str = "fr-FR-HenriNeural"
    #: Eleven v4: the most natural and expressive ElevenLabs model (September 2026).
    elevenlabs_model: str = "eleven_v4"
    #: Model of the generated sound effects (``eleven_text_to_sound_v2`` as a fallback).
    sfx_model: str = "eleven_text_to_sound_v3"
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
    #: A dedicated call writes the plan of scene 1 just before it is drawn (#467).
    first_image: bool = True
    #: Burnt into every image when not empty. The caption already says the images are generated.
    label: str = ""
    #: Images generated at the same time.
    max_workers: int = 4
    #: "auto": landscape images are shown whole over a blurred copy of
    #: themselves, portrait ones fill the screen; "cover": always fill; "blur": always show whole.
    fit: str = "auto"
    #: In "auto" mode, images wider than this width/height ratio are not cropped.
    blur_above_ratio: float = 0.8


class WaveSpeedConfig(BaseModel):
    """WaveSpeedAI, which makes the clips (``WAVESPEED_API_KEY``)."""

    base_url: str = "https://api.wavespeed.ai/api/v3"
    #: Clip creations a minute. A new account ("Bronze") is allowed 5 a minute and 2 running at once;
    #: a top-up raises both. The third clip waits in WaveSpeed's queue, it is not refused.
    requests_per_minute: float = 5


class ClipsConfig(BaseModel):
    """Animated clips: each key frame becomes the first frame of a short clip (MAGI-2, 0.08 $ per second)."""

    #: False: the key frames are shown as stills with a Ken Burns effect (no cost).
    enabled: bool = True
    #: Name of the model, used in the credits and in the cache key of the clips.
    model: str = "magi-2"
    wavespeed: WaveSpeedConfig = Field(default_factory=WaveSpeedConfig)
    #: scene : the clip animates the scene's motion from its first frame; legacy : the previous small-movement prompt.
    motion_style: Literal["scene", "legacy"] = "scene"
    #: Durations accepted by the model, in whole seconds.
    min_duration: int = 4
    max_duration: int = 30
    #: Seconds added to a scene before rounding up the clip length (room for the cut).
    margin: float = 0.3
    #: A clip shorter than its scene is slowed down to this speed at most (0.8 = 80 %), then its last frame is held.
    min_speed: float = 0.8
    #: Clips generated at the same time (5 at most).
    max_workers: int = 4
    #: Seconds between two status checks of one clip.
    poll_interval: float = 10.0
    #: Minutes to wait for one clip before giving up (the task keeps running; resume picks it up).
    timeout_minutes: float = 20.0
    #: Price per generated second (USD): cost shown before generating and recorded per clip
    #: (MAGI-2, 4 to 30 s; checked on 8 December 2026).
    price_per_second: float = 0.08
    #: Mean frame-to-frame difference (grey, 0-255) of the hook clip's first second under which the Animation stage
    #: warns that it hardly moves (#110). 0 switches the warning off. A first guess: adjust it on real clips.
    hook_min_motion: float = Field(default=0.1, ge=0)


class CaptionsConfig(BaseModel):
    #: Family name, as written in the font file.
    font: str = "Titan One"
    font_size: int = 90
    #: Folder with the .ttf/.otf files of ``font`` (avoids relying on installed fonts).
    fonts_dir: str = "assets/fonts"
    highlight_color: str = "&H00FFFF&"
    highlight_scale: int = 115
    #: The key word of a scene (``Scene.emphasis``) is written in this font (#376); empty = the font of the others.
    emphasis_font: str = "Playball"
    outline: int = 6
    #: Distance from the bottom edge; keeps captions above the platforms' buttons.
    margin_v: int = 650
    #: 1 or 2 lines shown together (#315); ``words_per_group`` and ``max_chars_per_group`` are limits per line (#408).
    lines: int = Field(default=1, ge=1, le=2)
    words_per_group: int = 2
    max_chars_per_group: int = 16
    #: Reading speed (characters per second) above which a caption group is reported (a warning, never a block).
    max_cps: float = Field(default=30.0, gt=0)
    #: Show those warnings at all (changes nothing in the video).
    warn_reading: bool = True
    #: Numbers written in words are shown in digits (``numbers_fr``, #304). The voice and the script do not change.
    digits: bool = True


class PunchInConfig(BaseModel):
    """A tighter framing from the first frame of every scene but the first: the cut is felt.

    The framing is kept for the whole scene (the camera never turns back), and the scene's move goes on from it.
    """

    enabled: bool = True
    #: Extra zoom of the framing (0.08 = 8 %).
    zoom: float = 0.08


class FlashConfig(BaseModel):
    """White flash at the start of the scenes chosen in the Montage stage (``assembly.json``)."""

    #: Frames of the fade from white; inside the start of the scene, its length never changes.
    frames: int = 4


class DuckingConfig(BaseModel):
    """The music goes down under the voice and comes back in the silences (sidechain compression)."""

    enabled: bool = True
    #: Linear level of the voice from which the music is compressed (0 to 1).
    threshold: float = 0.1
    ratio: float = 3.0
    #: Milliseconds the music takes to come back after the voice.
    release: int = 400


class AmbienceConfig(BaseModel):
    """The background sound of a scene (#276), mixed under the voice like the music."""

    #: Level of the sound before ducking (1.0 = as generated). A first estimate, to tune by ear.
    ambience_volume: float = Field(default=0.35, ge=0.0, le=2.0)
    #: Fade-in and fade-out of each sound, inside its scene (seconds).
    ambience_fade: float = Field(default=0.15, ge=0.0, le=2.0)
    #: Claude model that translates the typed French description into English.
    translate_model: str = "claude-haiku-5-5"


class AssemblerConfig(BaseModel):
    #: « diagram » = « schéma animé » (#513): one diagram filmed by a camera, without any cut.
    montage: Literal["classic", "diagram"] = "classic"
    ken_burns: bool = True
    #: Extra zoom reached at the end of a scene (0.18 = 18 %; short scenes need a visible motion).
    ken_burns_zoom: float = 0.18
    #: Zoom of the camera on a 2D scene (#409), softer than on a still image: 0.10 = 10 %, pans included.
    motion2d_zoom: float = Field(default=0.10, ge=0.0, le=0.4)
    #: Depth of the 2D scenes (#422): the finished picture moves more where it is near. « flat » = the camera of #409.
    motion2d_depth: Literal["soft", "strong", "flat"] = "soft"
    #: The zoom never changes by more than this between two frames of a scene (0.006 = 0.6 %): no jerk.
    max_zoom_step: float = 0.006
    #: Sequence of camera moves of the still images, repeated (deterministic: the same run gives the same edit).
    #: Length of the slide between two scenes, when the Montage asks for one (#306).
    transition_frames: int = Field(default=6, ge=2, le=15)
    ken_burns_moves: list[Literal["in", "out", "left", "right"]] = Field(
        default_factory=lambda: ["in", "out", "left", "right"]  # type: ignore[arg-type]
    )
    punch_in: PunchInConfig = Field(default_factory=PunchInConfig)
    flash: FlashConfig = Field(default_factory=FlashConfig)
    ducking: DuckingConfig = Field(default_factory=DuckingConfig)
    ambience: AmbienceConfig = Field(default_factory=AmbienceConfig)
    #: Optional background music, looped if shorter than the video.
    music_path: str = "assets/music/background.mp3"
    music_volume: float = 0.3
    #: Music of the videos that do not choose one: a catalogue id, ``"mine"`` (``music_path``), ``"none"``, or ``""``
    #: (``music_path`` if the file exists, else no music).
    music_default: str = ""
    #: Folder of the user's own music (absolute, ``~`` accepted), referenced and never copied: each file is offered as
    #: ``user:<file name>`` under « Ma musique ». Empty = none.
    music_folder: str = ""
    #: Fade-in at the start and fade-out over the last seconds of the video (seconds).
    music_fade_in: float = 0.5
    music_fade_out: float = 1.5
    #: Add « Musique : titre – artiste (CC0) » to the credits and to the post caption (CC0 asks for no credit).
    music_credit: bool = False
    voice_volume: float = 1.0
    fps: int = 30
    resolution: str = "1080x1920"

    @field_validator("music_folder")
    @classmethod
    def _music_folder_is_absolute(cls, value: str) -> str:
        return check_absolute(value)

    @property
    def size(self) -> tuple[int, int]:
        """Return (width, height) parsed from ``resolution``."""
        width, height = self.resolution.lower().split("x")
        return int(width), int(height)


class ClaudePrice(BaseModel):
    """USD per million tokens. Above ``long_prompt_threshold`` prompt tokens, the ``long_*`` prices apply."""

    input: float
    output: float
    cache_read: float
    cache_write: float
    long_prompt_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None
    long_cache_read: float | None = None
    long_cache_write: float | None = None


def _claude_prices() -> dict[str, ClaudePrice]:
    return {
        "claude-sonnet-5-6": ClaudePrice(input=2.0, output=10.0, cache_read=0.10, cache_write=2.50),
        # Kept for what was spent before #453.
        "claude-sonnet-5-5": ClaudePrice(input=2.0, output=10.0, cache_read=0.10, cache_write=2.50),
        "claude-haiku-5-5": ClaudePrice(
            input=0.10,
            output=0.50,
            cache_read=0.01,
            cache_write=0.125,
            long_prompt_threshold=100_000,
            long_input=0.50,
            long_output=2.50,
            long_cache_read=0.05,
            long_cache_write=0.625,
        ),
    }


class PricingConfig(BaseModel):
    """Price list used to turn what each API reports (tokens, characters, images, seconds) into dollars.

    No API used here returns a price in its answer: the amount recorded for a call is the billed quantity
    it reports × these prices (``source: "tarif"``). Read on 8 December 2026 from the official pricing
    pages; update ``version`` when you change a price. The MAGI-2 price is ``clips.price_per_second``.
    """

    #: Date of the price list, recorded with every cost entry.
    version: str = "2026-12-24"
    #: https://platform.claude.com/docs/en/about-claude/pricing (USD per million tokens; thinking = output).
    claude: dict[str, ClaudePrice] = Field(default_factory=_claude_prices)
    #: Claude web search, USD per 1,000 searches (a search that fails is not billed).
    web_search_per_1000: float = 10.0
    #: ElevenLabs API, USD per 1,000 characters (https://elevenlabs.io/pricing/api). Same price on every plan.
    elevenlabs_per_1000_chars: dict[str, float] = Field(
        default_factory=lambda: {
            "eleven_v4": 0.08,
            "eleven_v3": 0.08,
            "eleven_multilingual_v2": 0.08,
            "eleven_flash_v2_5": 0.04,
            "eleven_turbo_v2_5": 0.04,
        }
    )
    #: ElevenLabs sound effects, USD per minute generated. Copied from https://elevenlabs.io/pricing/api (read on
    #: ``elevenlabs_sfx_price_date``, 0.12 $ a minute for every plan): to confirm at the first real call.
    elevenlabs_sfx_per_minute: float = 0.12
    elevenlabs_sfx_price_source: str = "https://elevenlabs.io/pricing/api"
    elevenlabs_sfx_price_date: str = "2026-12-11"
    #: Eleven Music, USD per minute (https://elevenlabs.io/pricing/api, read on ``elevenlabs_music_price_date``).
    #: How the call is billed (length asked or measured, rounding) is unknown: to confirm at the first real call.
    elevenlabs_music_per_minute: float = 0.15
    elevenlabs_music_price_source: str = "https://elevenlabs.io/pricing/api"
    elevenlabs_music_price_date: str = "2026-12-11"
    #: Gemini image models, USD per generated image by ``visuals.image_size`` (https://ai.google.dev/gemini-api/docs/pricing).
    gemini_image_by_size: dict[str, float] = Field(
        default_factory=lambda: {"0.5K": 0.045, "1K": 0.067, "2K": 0.101, "4K": 0.151}
    )
    #: Gemini image models: text and image input, USD per million tokens.
    gemini_input_per_million: float = 0.50
    #: Gemini image models: text and thinking output, USD per million tokens.
    gemini_text_output_per_million: float = 3.0
    #: Euros for one dollar, typed by hand (≈ 1,08 $ pour 1 € début décembre 2026). No service is called for it.
    usd_to_eur: float = 0.925
    #: Monthly budget for every paid service together, in euros.
    monthly_budget_eur: float = 50.0


#: The only settings a stage state depends on (#313): a closed list, without any secret nor switch read from the
#: environment alone. The app and ``video-gen status`` must read the same values for them.
STATE_FIELDS = (
    "project",
    "factcheck",
    "hook",
    "voice",
    "elevenlabs_voice_id",
    "music",
    "visuals",
    "clips",
    "captions",
    "assembler",
)
#: French name of each of these settings, for the line of ``status`` that says where they come from.
_STATE_LABELS = {
    "project": "format",
    "factcheck": "vérification",
    "hook": "accroche",
    "voice": "voix",
    "elevenlabs_voice_id": "voix",
    "music": "montage",
    "visuals": "images",
    "clips": "animation",
    "captions": "sous-titres",
    "assembler": "montage",
}


class Settings(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    factcheck: FactCheckConfig = Field(default_factory=FactCheckConfig)
    review: ReviewConfig = Field(default_factory=ReviewConfig)
    proofreading: ProofreadingConfig = Field(default_factory=ProofreadingConfig)
    hook: HookConfig = Field(default_factory=HookConfig)
    titles: TitleConfig = Field(default_factory=TitleConfig)
    archive: ArchiveConfig = Field(default_factory=ArchiveConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    pauses: PausesConfig = Field(default_factory=PausesConfig)
    music: MusicConfig = Field(default_factory=MusicConfig)
    visuals: VisualsConfig = Field(default_factory=VisualsConfig)
    clips: ClipsConfig = Field(default_factory=ClipsConfig)
    captions: CaptionsConfig = Field(default_factory=CaptionsConfig)
    assembler: AssemblerConfig = Field(default_factory=AssemblerConfig)
    pricing: PricingConfig = Field(default_factory=PricingConfig)

    # From environment (read when Settings() is instantiated)
    anthropic_api_key: str = _env("ANTHROPIC_API_KEY")
    #: Optional Admin key (``sk-ant-admin…``), only to read the real spend (balances, #125).
    anthropic_admin_key: str = _env("ANTHROPIC_ADMIN_KEY")
    elevenlabs_api_key: str = _env("ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = _env("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    use_elevenlabs: bool = _env_bool("USE_ELEVENLABS", "true")
    gemini_api_key: str = _env("GEMINI_API_KEY")
    wavespeed_api_key: str = _env("WAVESPEED_API_KEY")
    output_dir: Path = _env_path("OUTPUT_DIR", "output")
    temp_dir: Path = _env_path("TEMP_DIR", "temp")
    log_level: str = _env("LOG_LEVEL", "INFO")

    #: Files the CLI read them from, and what the app's ``settings.json`` replaced (for ``status``).
    _source: str = PrivateAttr(default="")
    _from_app: tuple[str, ...] = PrivateAttr(default=())

    @property
    def source(self) -> str:
        return self._source

    @property
    def from_app(self) -> tuple[str, ...]:
        """French names of the settings taken from the app's ``settings.json`` instead of the CLI's own."""
        return self._from_app

    def state_view(self) -> Settings:
        """Only what the stage states may depend on (:data:`STATE_FIELDS`).

        Everything else is a fixed default, never a key nor an environment variable: a state is then the same
        whoever computes it (the app's server has no key, the CLI reads them from ``.env``).
        """
        values: dict[str, Any] = {name: getattr(self, name) for name in STATE_FIELDS}
        values |= {name: "" for name in SECRET_FIELDS}
        values |= {"use_elevenlabs": True, "output_dir": self.output_dir, "temp_dir": self.temp_dir}
        return Settings.model_construct(pricing=PricingConfig(), log_level="INFO", **values)


#: Settings fields that hold secrets: read from the
#: environment only, never from or to a settings file. The app keeps them in the macOS keychain.
SECRET_FIELDS = (
    "anthropic_api_key",
    "anthropic_admin_key",
    "elevenlabs_api_key",
    "gemini_api_key",
    "wavespeed_api_key",
)


def app_support_dir() -> Path:
    """``~/Library/Application Support/Video Generator`` (``~/.config/video-generator`` off macOS)."""
    forced = os.getenv("VIDEO_GEN_APP_SUPPORT", "").strip()
    if forced:
        return Path(forced).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Video Generator"
    return Path.home() / ".config" / "video-generator"


def _with_app_settings(settings: Settings) -> Settings:
    """CLI mode: the app's ``settings.json``, when it exists, wins for the settings of the stage states (#313).

    Raises:
        ValueError: if the file is not readable JSON or does not match the settings model.
    """
    path = app_support_dir() / "settings.json"
    if not path.exists():
        return settings
    try:
        stored = json.loads(path.read_text(encoding="utf-8")) or {}
        own = settings.model_dump(mode="json")
        merged = dict(own)
        for name in STATE_FIELDS:
            if name in stored:
                value = stored[name]
                merged[name] = _overlay(own[name], value) if isinstance(value, dict) else value
        result = Settings.model_validate(merged)
    except (OSError, ValueError) as e:
        raise ValueError(f"Réglages de l'application illisibles ({path}) : {e}") from e
    after = result.model_dump(mode="json")
    result._from_app = tuple(dict.fromkeys(_STATE_LABELS[n] for n in STATE_FIELDS if after[n] != own[n]))
    result._source = f"{settings.source} et {path}"
    return result


def _overlay(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in over.items():
        nested = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = _overlay(merged[key], value) if nested else value
    return merged


def _resolve_dirs(settings: Settings) -> Settings:
    settings.output_dir = data_path(settings.output_dir)
    settings.temp_dir = data_path(settings.temp_dir)
    return settings


#: Options removed in #452: section, key, the value that asked for the removed behaviour, what happens now.
_REMOVED_OPTIONS: tuple[tuple[str, str, object, str], ...] = (
    ("clips", "provider", "sandai", "le fournisseur Sand AI a été retiré : les clips passent par WaveSpeedAI"),
    ("assembler", "from_segments", False, "le montage en une passe a été retiré : montage à partir des scènes"),
    ("project", "pacing", "varied", "le rythme « varied » a été retiré : rythme régulier"),
    ("voice", "beat_pauses", True, "les pauses de voix entre temps du récit ont été retirées"),
)
_warned: set[tuple[str, str, str]] = set()


def _warn_removed_options(data: object, source: object) -> None:
    """Say, once per file and option, that an old settings file asks for something that no longer exists.

    The file still loads (unknown keys are ignored). Only a value that asked for the removed behaviour is reported:
    the app's ``settings.json`` holds every default, which changes nothing for anyone.
    """
    if not isinstance(data, dict):
        return
    for section, key, asked, outcome in _REMOVED_OPTIONS:
        holder = data.get(section)
        if isinstance(holder, dict) and holder.get(key) == asked and (str(source), section, key) not in _warned:
            _warned.add((str(source), section, key))
            logger.warning(f"Réglage {section}.{key} ignoré ({source}) : {outcome}.")


def load_settings(config_path: str | Path | None = None, settings_json: str | Path | None = None) -> Settings:
    """Load the settings, again on every call (nothing is cached between two calls).

    CLI mode: ``.env`` (data folder, then project root, then current folder),
    environment variables, then ``config/settings.yaml`` of the data folder,
    else the default one shipped with the code.

    App mode (see :func:`app_mode`) or ``settings_json`` given: only the JSON
    file and the environment; see :func:`load_app_settings`.

    Relative paths (output, temp) are resolved against the data folder.
    """
    if settings_json is not None or app_mode():
        path = settings_json or os.getenv("VIDEO_GEN_SETTINGS_JSON", "").strip() or None
        return load_app_settings(path)
    global ENV_FILE
    ENV_FILE = find_env_file(find_project_root(), data=data_root())
    load_env_file(ENV_FILE)
    if config_path is None:
        user = data_path(SETTINGS_FILE)
        path = user if user.exists() else resource_path(SETTINGS_FILE)
    else:
        path = data_path(config_path)
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    _warn_removed_options(data, path)
    settings = Settings(**data)
    settings._source = str(path)
    return _resolve_dirs(_with_app_settings(settings))


def load_app_settings(path: str | Path | None = None) -> Settings:
    """Settings of the app: a JSON file validated by :class:`Settings`, keys from the environment only.

    ``.env`` and ``config/settings.yaml`` are never read, even when present in
    the working folder. Secret fields found in the JSON are ignored: the app
    passes keys to the worker through its environment, never through a file.

    Raises:
        ValueError: if the file is not valid JSON or does not match the settings model.
    """
    global ENV_FILE
    ENV_FILE = None
    data: dict[str, Any] = {}
    if path is not None and Path(path).exists():
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8")) or {}
        except json.JSONDecodeError as e:
            raise ValueError(f"Réglages illisibles ({path}) : {e}") from e
    for name in SECRET_FIELDS:
        data.pop(name, None)
    _warn_removed_options(data, path)
    return _resolve_dirs(Settings.model_validate(data))


def settings_to_json(settings: Settings) -> dict[str, Any]:
    """What the app may store in ``settings.json``: everything but the secrets."""
    return settings.model_dump(mode="json", exclude=set(SECRET_FIELDS))


#: Duration a video may be given (seconds): bounds of the minimum and the maximum, and widest gap between them.
DURATION_BOUNDS = (20, 90)
DURATION_MAX_SPREAD = 40


def check_duration(low: int, high: int) -> tuple[int, int]:
    """Validate a per-video duration ``[low, high]`` in seconds (French message on error)."""
    lo_bound, hi_bound = DURATION_BOUNDS
    if low > high:
        raise ValueError(f"Durée visée incorrecte : le minimum ({low} s) dépasse le maximum ({high} s).")
    if low < lo_bound or high > hi_bound:
        raise ValueError(f"Durée visée de {low}-{high} s refusée : elle doit rester entre {lo_bound} et {hi_bound} s.")
    if high - low > DURATION_MAX_SPREAD:
        raise ValueError(
            f"Durée visée de {low}-{high} s refusée : l'écart entre le minimum et le maximum "
            f"ne peut pas dépasser {DURATION_MAX_SPREAD} s."
        )
    return low, high


def parse_duration(text: str) -> tuple[int, int]:
    """Read ``"50-70"`` (the CLI's ``--duration``) and validate it."""
    parts = text.strip().replace("–", "-").split("-")
    try:
        low, high = (int(part) for part in parts)
    except ValueError as e:
        raise ValueError(
            f"Durée visée « {text} » illisible : écrivez deux nombres de secondes, par exemple 50-70."
        ) from e
    return check_duration(low, high)


def scene_count_for(duration: tuple[int, int]) -> list[int]:
    """Number of scenes that goes with a duration: a scene lasts 3 to 4 seconds."""
    low, high = duration
    return [round(low / 4), round(high / 3)]


def with_duration(settings: Settings, duration: tuple[int, int] | list[int] | None) -> Settings:
    """Settings for a video that has its own duration (the scene count follows it); unchanged when ``None``."""
    if duration is None:
        return settings
    low, high = duration
    project = settings.project.model_copy(
        update={"target_duration_seconds": [low, high], "scene_count": scene_count_for((low, high))}
    )
    return settings.model_copy(update={"project": project})


def round_duration(seconds: tuple[int, int] | list[int]) -> tuple[int, int]:
    """A suggested duration rounded to multiples of 5 s and brought back inside the allowed bounds."""
    low, high = seconds
    low, high = int(5 * round(low / 5)), int(5 * round(high / 5))
    lo_bound, hi_bound = DURATION_BOUNDS
    low = max(lo_bound, min(low, hi_bound - 5))
    high = min(hi_bound, max(high, low + 5))
    if high - low > DURATION_MAX_SPREAD:
        high = low + DURATION_MAX_SPREAD
    return low, high
