"""EXPERIMENTAL (#166, to be removed after the decision): a bench to judge a « parallax » mode before building it.

For 3 key frames of a real run, :func:`run` makes four videos to compare, each rendered at 4 s and 7 s:

- **V0**: the still image with the current Ken Burns (free);
- **V1**: two layers drawn by Gemini (the decor without characters, the characters on flat green keyed out by FFmpeg);
- **V2**: three planes cut from a depth map (Atlas Cloud, Depth Anything V2) by FFmpeg thresholds;
- **V3**: the MAGI-2 clip already in the run, when there is one (nothing is generated).

Everything is written in ``<run>/bench_parallaxe/`` and nothing else of the run changes. Each plane moves like
``camera.py`` (#89): one way, speed bounded by ``assembler.max_zoom_step``, soft start; the planes only differ by
their amplitude. No effect shifts anything against a voice: the bench has no voice, and each video lasts exactly its
number of frames. Nothing here is published; every picture is AI generated.

Paid calls (one per entry, never sent again after an answer): 2 Gemini images and 1 depth map per scene. Without
``--yes`` only the plan and its cost are printed.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import random
import subprocess
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import requests
from loguru import logger
from pydantic import BaseModel, Field
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from . import costs
from . import run_state as rs
from .assembler import Assembler
from .camera import CameraPlan, plan_camera, x_expression, y_expression, zoom_expression
from .config import Settings
from .motion_writer import write_json_atomic
from .run_lock import run_lock
from .script_models import Script
from .tools import ffmpeg, ffprobe
from .visuals import scene_image
from .visuals.ai_image import GeminiImageGenerator
from .visuals.prompts import keyframe_prompt, scene_cast

BENCH_DIR = "bench_parallaxe"
INDEX = "index.json"
PAGE = "comparaison.html"
SECONDS = (4, 7)
#: At most this many scenes: the announced ceiling of the bench is 1 $ (3 scenes ≈ 0,41 $).
MAX_SCENES = 5
ATLAS_KEY = "ATLAS_API_KEY"
ATLAS_BASE = "https://api.atlascloud.ai/api/v1/model"
ATLAS_MODEL = "depth-anything/depth-anything-v2/depth-estimation"
VARIANTS = {
    "V0": "Image fixe, Ken Burns actuel (1 plan)",
    "V1": "Couches Gemini (décor + personnages détourés)",
    "V2": "Carte de profondeur (3 plans)",
    "V4": "Fond propre + profondeur (3 plans, sans fantôme)",
    "V5": "3 couches Gemini (fond, personnages, premier plan)",
    "V6": "Image clé conçue pour le parallaxe + couches Gemini",
}
#: Variants made when ``--variantes`` is not given (V2 stays available to compare; V3 was removed in round 2).
DEFAULT_VARIANTS = ("V0", "V1", "V4", "V5", "V6")
#: What each variant needs (fields of :class:`SceneBench`, ``depth`` = the depth map). Free when already in the cache.
NEEDS = {
    "V0": (),
    "V1": ("gemini_background", "gemini_characters"),
    "V2": ("depth",),
    "V4": ("gemini_background", "depth"),
    "V5": ("gemini_clean_background", "gemini_characters", "gemini_foreground"),
    "V6": ("parallax_keyframe", "parallax_background", "parallax_characters"),
}
#: Share of the Ken Burns amplitude each plane uses (far = slow, near = fast).
SHARES_V1 = (0.5, 1.5)
SHARES_V2 = (0.4, 1.0, 1.8)
#: Round 2: far / characters / foreground objects (V5).
SHARES_V5 = (0.5, 1.0, 1.6)
#: A foreground picture with less alpha than this share of its area has no object: no plane is added.
EMPTY_FOREGROUND = 0.01
#: Depth (0 = far, 1 = near) from which a pixel belongs to the middle and near planes (cumulative: no hole).
DEPTH_MID, DEPTH_NEAR = 0.40, 0.65
#: The far plane is a little larger than the others, so what a moving plane uncovers is already behind it.
FAR_ENLARGE = 1.06

BACKGROUND_PROMPT = (
    "Reference image 1 is a finished frame of a hand-drawn 2D cartoon. Redraw this exact frame with the same "
    "composition, decor, perspective, colours, outlines and light, but REMOVE every character, person and animal: "
    "the places they occupied show the decor behind them, completely drawn. Nothing else changes. No text."
)
CLEAN_BACKGROUND_PROMPT = (
    "Reference image 1 is a finished frame of a hand-drawn 2D cartoon. Redraw this exact frame with the same "
    "composition, decor, perspective, colours, outlines and light, but REMOVE every character, person and animal "
    "AND every object of the foreground (anything between the camera and the characters, or overlapping them): "
    "only the decor behind them remains, completely drawn. Nothing else changes. No text."
)
FOREGROUND_PROMPT = (
    "Reference image 1 is a finished frame of a hand-drawn 2D cartoon. Redraw ONLY the foreground objects of this "
    "frame (those closest to the camera, in front of the characters or of the decor) at exactly the same position, "
    "size, colours and outline, on a perfectly flat, uniform pure green background (#00FF00): no decor, no ground, "
    "no shadow, no gradient. Do NOT draw any character, person or animal. The objects contain no green. If the frame "
    "has no foreground object, return a completely flat pure green image. No text."
)
COMPOSITION_PROMPT = (
    "Composition for a layered parallax animation (do not change the story of the scene, only its composition): "
    "three clearly separated depth planes, a simple foreground, a middle ground with the characters, and a readable "
    "decor in the background. Every character is shown whole and is NEVER hidden, even partly, by an object or by "
    "another character: no object passes in front of a character, and the foreground objects stay on the edges of "
    "the frame without covering any character. Bold silhouettes, clean outlines, flat colour areas; no character is "
    "cut by the edge of the frame. Keep the decor behind the characters free of critical detail (it will be redrawn "
    "without them). Same mood, palette, era and 2D style as the rest of the video."
)
CHARACTERS_PROMPT = (
    "Reference image 1 is a finished frame of a hand-drawn 2D cartoon. Redraw ONLY the characters of this frame, at "
    "exactly the same position, size, pose, colours and outline, on a perfectly flat, uniform pure green background "
    "(#00FF00): no decor, no ground, no shadow, no gradient. The characters contain no green. No text. "
    "The following reference images show the faces and clothes of the characters."
)


# ------------------------------------------------------------------ index


class VariantResult(BaseModel):
    variant: str
    seconds: int
    file: str
    key: str
    frames: int
    render_seconds: float
    size_bytes: int


class SceneBench(BaseModel):
    """What was made for one scene; every path is relative to ``bench_parallaxe/``."""

    gemini_background: str | None = None
    gemini_characters: str | None = None
    #: Round 2 (V5): the decor without characters nor foreground objects, and the foreground objects on green.
    gemini_clean_background: str | None = None
    gemini_foreground: str | None = None
    #: True when Gemini returned a flat green picture: the scene has no foreground object.
    foreground_empty: bool | None = None
    #: Round 2 (V6): a key frame drawn for the parallax, then its decor and its characters.
    parallax_keyframe: str | None = None
    parallax_background: str | None = None
    parallax_characters: str | None = None
    depth_map: str | None = None
    #: Id of the depth task once it was created (billed): a new run polls it, never creates another.
    depth_task: str | None = None
    paid_calls: int = 0
    usd: float = 0.0
    #: What each paid asset cost (field name or ``depth`` → USD), to give a real cost by variant.
    asset_usd: dict[str, float] = Field(default_factory=dict)
    variants: list[VariantResult] = Field(default_factory=list)


class BenchIndex(BaseModel):
    version: int = 1
    note: str = "Banc d'essai expérimental (#166, #174) : images générées par IA, rien à publier."
    parameters: dict[str, Any] = Field(default_factory=dict)
    scenes: dict[str, SceneBench] = Field(default_factory=dict)

    @classmethod
    def load(cls, folder: Path) -> BenchIndex:
        try:
            return cls.model_validate_json((folder / INDEX).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(folder / INDEX, self.model_dump(mode="json"))


# ------------------------------------------------------------------ plan and cost


@dataclass(frozen=True)
class PlanItem:
    """What one variant of one scene still has to pay (assets already in the cache cost nothing)."""

    variant: str
    gemini_images: int
    depth_calls: int
    usd: float


@dataclass(frozen=True)
class PlanLine:
    scene: int
    items: tuple[PlanItem, ...]

    @property
    def gemini_images(self) -> int:
        return sum(item.gemini_images for item in self.items)

    @property
    def depth_calls(self) -> int:
        return sum(item.depth_calls for item in self.items)

    @property
    def usd(self) -> float:
        return round(sum(item.usd for item in self.items), 4)


def parse_variants(text: str | None) -> list[str]:
    """``"V0,V1,V4"`` → the variants to make, in a fixed order (default: :data:`DEFAULT_VARIANTS`).

    Raises:
        ValueError: French message for an unknown variant (``V3`` no longer exists).
    """
    if text is None or not text.strip():
        return list(DEFAULT_VARIANTS)
    asked = {part.strip().upper() for part in text.split(",") if part.strip()}
    unknown = sorted(asked - set(VARIANTS))
    if unknown:
        extra = " (V3, le clip IA, a été retirée du banc)" if "V3" in unknown else ""
        raise ValueError(f"Variante inconnue : {', '.join(unknown)}{extra}. Possibles : {', '.join(VARIANTS)}.")
    return [name for name in VARIANTS if name in asked]


def parse_scenes(text: str) -> list[int]:
    """``"2,5,9"`` → [2, 5, 9] (from 0, no duplicate).

    Raises:
        ValueError: French message for a bad list or more than :data:`MAX_SCENES` scenes.
    """
    try:
        scenes = sorted({int(part) for part in text.split(",") if part.strip()})
    except ValueError as e:
        raise ValueError(f"--scenes attend des numéros séparés par des virgules (ex. 2,5,9), reçu : {text!r}") from e
    if not scenes or scenes[0] < 0:
        raise ValueError("--scenes attend au moins une scène, à partir de 0 (ex. 2,5,9).")
    if len(scenes) > MAX_SCENES:
        raise ValueError(f"Le banc est limité à {MAX_SCENES} scènes (coût annoncé : moins de 1 $).")
    return scenes


def _asset_done(entry: SceneBench, folder: Path, asset: str) -> bool:
    """True when the asset is in the cache (its file is there, or its paid depth task already exists)."""
    if asset == "depth":
        return entry.depth_task is not None or (entry.depth_map is not None and (folder / entry.depth_map).is_file())
    name = getattr(entry, asset)
    return name is not None and (folder / name).is_file()


def missing_assets(entry: SceneBench | None, folder: Path, variants: list[str]) -> dict[str, list[str]]:
    """Per variant, the assets it is the first to need and that are not in the cache (each is paid once)."""
    entry = entry or SceneBench()
    seen: set[str] = set()
    out: dict[str, list[str]] = {}
    for name in variants:
        todo = [a for a in NEEDS[name] if a not in seen and not _asset_done(entry, folder, a)]
        seen.update(NEEDS[name])
        out[name] = todo
    return out


def make_plan(
    settings: Settings, run_dir: Path, scenes: list[int], variants: list[str] | None = None
) -> list[PlanLine]:
    """What the bench would pay, scene by scene and variant by variant, without calling anything."""
    variants = variants or list(DEFAULT_VARIANTS)
    folder = run_dir / BENCH_DIR
    index = BenchIndex.load(folder)
    one_image = costs.estimate_images(settings, 1).usd_high
    lines = []
    for i in scenes:
        todo = missing_assets(index.scenes.get(str(i)), folder, variants)
        items = []
        for name in variants:
            depth = int("depth" in todo[name])
            gemini = len(todo[name]) - depth
            items.append(
                PlanItem(
                    name, gemini, depth, round(gemini * one_image + depth * settings.pricing.atlas_depth_per_image, 4)
                )
            )
        lines.append(PlanLine(i, tuple(items)))
    return lines


# ------------------------------------------------------------------ depth service (Atlas Cloud)


def _retry_connection(error: BaseException) -> bool:
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return error.response.status_code == 429 or error.response.status_code >= 500
    return isinstance(error, requests.ConnectionError | requests.Timeout)


class AtlasDepthClient:
    """Depth Anything V2 on Atlas Cloud: upload the image, create the task, poll it, download the grey map.

    Documented at https://www.atlascloud.ai/models/depth-anything/depth-anything-v2/depth-estimation and
    https://www.atlascloud.ai/docs/en/upload-files (read on 14 December 2026; not run against the real service).
    The key only travels in the ``Authorization`` header of Atlas requests: never in a log, a file or the download
    of the result (another host).
    """

    def __init__(self, key: str) -> None:
        self._headers = {"Authorization": f"Bearer {key}"}

    @retry(
        retry=retry_if_exception(_retry_connection),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=20),
        reraise=True,
    )
    def upload(self, path: Path) -> str:
        """Send the key frame (free) and get a temporary URL."""
        with path.open("rb") as handle:
            resp = requests.post(
                f"{ATLAS_BASE}/uploadMedia", headers=self._headers, files={"file": handle}, timeout=120
            )
        resp.raise_for_status()
        body = resp.json()
        url = body.get("url") or (body.get("data") or {}).get("url") or (body.get("data") or {}).get("download_url")
        if not url:
            raise ValueError("Atlas Cloud n'a pas renvoyé d'adresse pour l'image envoyée.")
        return str(url)

    def submit(self, image_url: str) -> str:
        """Create the (billed) depth task. Sent once: a task is never created twice."""
        resp = requests.post(
            f"{ATLAS_BASE}/generateImage",
            headers={**self._headers, "Content-Type": "application/json"},
            json={"model": ATLAS_MODEL, "image": image_url},
            timeout=60,
        )
        resp.raise_for_status()
        body = resp.json()
        task = (body.get("data") or {}).get("id") or body.get("id")
        if not task:
            raise ValueError("Atlas Cloud n'a pas renvoyé d'identifiant de tâche.")
        return str(task)

    @retry(
        retry=retry_if_exception(_retry_connection),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=20),
        reraise=True,
    )
    def _status(self, task: str) -> dict[str, Any]:
        resp = requests.get(f"{ATLAS_BASE}/prediction/{task}", headers=self._headers, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        return data  # type: ignore[no-any-return]

    def wait(self, task: str, timeout: float = 300, every: float = 3) -> str:
        """URL of the depth map once the task is done.

        Raises:
            RuntimeError: when the task fails or does not finish in time (the task stays billed and is not recreated).
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = self._status(task)
            status = str(data.get("status", "")).lower()
            if status in ("completed", "succeeded"):
                outputs = data.get("outputs") or []
                if not outputs:
                    raise RuntimeError(f"La tâche de profondeur {task} est finie mais sans résultat.")
                return str(outputs[0])
            if status == "failed":
                raise RuntimeError(f"La tâche de profondeur {task} a échoué ({data.get('error') or 'sans détail'}).")
            time.sleep(every)
        raise RuntimeError(
            f"La tâche de profondeur {task} n'est pas finie après {int(timeout)} s : relancez la commande."
        )

    @staticmethod
    def download(url: str, target: Path) -> Path:
        """Fetch the result (no key sent: it is another host)."""
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        target.write_bytes(resp.content)
        return target


# ------------------------------------------------------------------ FFmpeg


def _run(cmd: list[str], what: str) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error(f"FFmpeg ({what}) : {result.stderr[-1500:]}")
        raise RuntimeError(
            f"FFmpeg a échoué ({what}) : {result.stderr.strip().splitlines()[-1] if result.stderr else ''}"
        )


def image_size(path: Path) -> tuple[int, int]:
    probe = subprocess.run(
        [
            ffprobe(),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def key_out_green(source: Path, target: Path) -> Path:
    """The characters of Gemini's green picture as a PNG with transparency (Gemini returns no alpha)."""
    vf = "format=rgba,chromakey=color=0x00FF00:similarity=0.30:blend=0.08,despill=type=green"
    _run(
        [ffmpeg(), "-v", "error", "-y", "-i", str(source), "-vf", vf, "-frames:v", "1", str(target)],
        "détourage du vert",
    )
    return target


def alpha_coverage(image: Path) -> float:
    """Share (0 to 1) of an RGBA picture that is not transparent, measured by FFmpeg on a 16x16 average."""
    out = subprocess.run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-i",
            str(image),
            "-vf",
            "format=rgba,extractplanes=a,scale=16:16:flags=area,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return sum(out) / (255 * len(out)) if out else 0.0


def depth_plane(image: Path, depth: Path, threshold: float, target: Path) -> Path:
    """The key frame cut where the depth map is at least ``threshold`` (brighter = closer), with a soft edge."""
    width, height = image_size(image)
    level = round(threshold * 255)
    graph = (
        f"[1:v]format=gray,scale={width}:{height},lut=y='if(gte(val\\,{level})\\,255\\,0)',gblur=sigma=2[m];"
        "[0:v]format=rgba[im];[im][m]alphamerge"
    )
    _run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-y",
            "-i",
            str(image),
            "-i",
            str(depth),
            "-filter_complex",
            graph,
            "-frames:v",
            "1",
            str(target),
        ],
        "plan de profondeur",
    )
    return target


def plane_plan(settings: Settings, frames: int, share: float) -> CameraPlan:
    """The camera of one plane: the scene's move « in » at ``share`` of the usual amplitude, under the speed bound."""
    scaled = settings.model_copy(deep=True)
    scaled.assembler.ken_burns_zoom = settings.assembler.ken_burns_zoom * share
    return plan_camera(scaled, 0, frames, "in")


def plane_filter(settings: Settings, source: int, plan: CameraPlan, label: str, enlarge: float = 1.0) -> str:
    """One plane: 2x canvas (so the motion stays smooth, as ``Assembler._zoompan``), then its own zoom."""
    width, height = settings.assembler.size
    fps = settings.assembler.fps
    crop = f"crop=iw/{enlarge}:ih/{enlarge}," if enlarge > 1 else ""
    return (
        f"[{source}:v]format=rgba,{crop}scale={2 * width}:{2 * height}:force_original_aspect_ratio=increase,"
        f"crop={2 * width}:{2 * height},setsar=1,"
        f"zoompan=z='{zoom_expression(plan)}':x='{x_expression(plan)}':y='{y_expression()}':d=1:s={width}x{height}:fps={fps}"
        f"[{label}]"
    )


def _encode_args(settings: Settings, frames: int) -> list[str]:
    fps = settings.assembler.fps
    return [
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-r",
        str(fps),
        "-pix_fmt",
        "yuv420p",
        "-frames:v",
        str(frames),
    ]


def _still_inputs(settings: Settings, layers: list[Path], frames: int) -> list[str]:
    fps = settings.assembler.fps
    args: list[str] = []
    for layer in layers:
        args += ["-loop", "1", "-framerate", str(fps), "-t", f"{frames / fps:.6f}", "-i", str(layer)]
    return args


def render_planes(
    settings: Settings,
    layers: list[Path],
    shares: tuple[float, ...],
    frames: int,
    target: Path,
    enlarge_far: bool | None = None,
) -> list[CameraPlan]:
    """Stack the layers (first = the back one) moving at their own speed, in exactly ``frames`` frames.

    The back plane is enlarged a little (:data:`FAR_ENLARGE`) so that a moving plane never uncovers an edge; by default
    only from three planes on (the round 1 rendering of V1 is kept as it was), ``enlarge_far`` forces it.
    """
    if enlarge_far is None:
        enlarge_far = len(layers) > 2
    plans = [plane_plan(settings, frames, share) for share in shares]
    parts = [
        plane_filter(settings, i, plan, f"p{i}", FAR_ENLARGE if i == 0 and enlarge_far else 1.0)
        for i, plan in enumerate(plans)
    ]
    stack = "[p0]"
    for i in range(1, len(layers)):
        stack += f"[p{i}]overlay=format=auto[o{i}];[o{i}]" if i < len(layers) - 1 else f"[p{i}]overlay=format=auto"
    graph = ";".join(parts) + ";" + stack + ",format=yuv420p"
    _run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-y",
            *_still_inputs(settings, layers, frames),
            "-filter_complex",
            graph,
            *_encode_args(settings, frames),
            str(target),
        ],
        f"{len(layers)} plans",
    )
    return plans


def render_still(settings: Settings, image: Path, frames: int, target: Path, work: Path) -> None:
    """V0: the Ken Burns of the final assembly on one plane (its own filter chain, with no cut effect)."""
    assembler = Assembler(settings)
    work.mkdir(parents=True, exist_ok=True)
    still = assembler.prepare_still(image, work / f"{target.stem}.jpg")
    chain = assembler._scene_filter(0, frames / settings.assembler.fps, None)
    _run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-y",
            *_still_inputs(settings, [still], frames),
            "-vf",
            chain,
            *_encode_args(settings, frames),
            str(target),
        ],
        "Ken Burns",
    )


# ------------------------------------------------------------------ the bench


def _sha(*parts: str | Path) -> str:
    digest = hashlib.sha256()
    for part in parts:
        if isinstance(part, Path):
            digest.update(part.read_bytes())
        else:
            digest.update(part.encode())
    return digest.hexdigest()[:16]


def _casts(run_dir: Path, scene: int) -> list[Path]:
    """Reference images of the characters shown in scene ``scene`` (those that exist), in ``scene_cast`` order."""
    try:
        script = Script.model_validate_json((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        names = [c.id for c in scene_cast(script, script.scenes[scene])]
    except (OSError, ValueError, IndexError):
        return []
    found = [run_dir / rs.VISUALS_DIR / "cast" / f"{name}.png" for name in names]
    return [path for path in found if path.is_file()]


def _keyframe_prompt(settings: Settings, run_dir: Path, scene: int) -> str:
    """The normal key frame prompt of the scene (as the pipeline builds it) plus the composition rules (V6 only)."""
    script = Script.model_validate_json((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    return f"{keyframe_prompt(settings.visuals.style, script, script.scenes[scene])} {COMPOSITION_PROMPT}"


def _check_keys(settings: Settings, plan: list[PlanLine]) -> str:
    missing = []
    if any(line.gemini_images for line in plan) and not settings.gemini_api_key:
        missing.append("GEMINI_API_KEY (dans .env ou l'environnement : la ligne de commande ne lit pas le trousseau)")
    key = os.environ.get(ATLAS_KEY, "").strip()
    if any(line.depth_calls for line in plan) and not key:
        missing.append(
            f"{ATLAS_KEY} (clé Atlas Cloud, à mettre dans l'environnement ou .env, jamais dans une commande)"
        )
    if missing:
        raise ValueError("Clé manquante : " + " ; ".join(missing) + ".")
    return key


#: Gemini assets: field → (short name for the log, prompt, field whose picture is the reference, with the cast?).
GEMINI_ASSETS: dict[str, tuple[str, str, str | None, bool]] = {
    "gemini_background": ("fond", BACKGROUND_PROMPT, "image", False),
    "gemini_characters": ("personnages", CHARACTERS_PROMPT, "image", True),
    "gemini_clean_background": ("fond sans premier plan", CLEAN_BACKGROUND_PROMPT, "image", False),
    "gemini_foreground": ("objets de premier plan", FOREGROUND_PROMPT, "image", False),
    "parallax_keyframe": ("image clé pour le parallaxe", "", None, True),
    "parallax_background": ("fond de l'image pour le parallaxe", BACKGROUND_PROMPT, "parallax_keyframe", False),
    "parallax_characters": ("personnages de l'image pour le parallaxe", CHARACTERS_PROMPT, "parallax_keyframe", True),
}


def _ensure_assets(
    settings: Settings,
    run_dir: Path,
    folder: Path,
    index: BenchIndex,
    i: int,
    image: Path,
    key: str,
    variants: list[str],
) -> SceneBench:
    """Make what the chosen variants miss. Each paid call is sent once and its result is kept at once."""
    entry = index.scenes.setdefault(str(i), SceneBench())
    todo = [a for name in variants for a in missing_assets(entry, folder, variants)[name]]
    if variants_need_depth(variants) and not (entry.depth_map and (folder / entry.depth_map).is_file()):
        todo.append("depth")  # a task already created is polled, never created again
    one_image = costs.estimate_images(settings, 1).usd_high
    gemini = GeminiImageGenerator(settings)
    cast = _casts(run_dir, i)
    with costs.context(run_dir, "bench"), costs.scene(i):
        for field in GEMINI_ASSETS:
            if field not in todo:
                continue
            label, prompt, source, with_cast = GEMINI_ASSETS[field]
            target = folder / f"scene_{i:02d}_{field}.png"
            if field == "gemini_background":
                target = folder / f"scene_{i:02d}_gemini_fond.png"
            if field == "gemini_characters":
                target = folder / f"scene_{i:02d}_gemini_personnages.png"
            if field == "parallax_keyframe":
                prompt = _keyframe_prompt(settings, run_dir, i)
                refs = list(cast)
            else:
                reference = image if source == "image" else folder / str(getattr(entry, source or ""))
                refs = [reference, *(cast if with_cast else [])]
            logger.info(f"Scène {i} : Gemini dessine : {label} (≈ {one_image:.3f} $)")
            gemini.generate(prompt, target, refs)
            setattr(entry, field, target.name)
            entry.paid_calls += 1
            entry.usd += one_image
            entry.asset_usd[field] = one_image
            if field == "gemini_foreground":
                (folder / ".travail").mkdir(parents=True, exist_ok=True)
                entry.foreground_empty = (
                    alpha_coverage(key_out_green(target, folder / ".travail" / "_mesure.png")) < EMPTY_FOREGROUND
                )
            index.save(folder)
        if "depth" in todo:
            _ensure_depth(settings, run_dir, folder, index, entry, i, image, key)
    return entry


def _ensure_depth(
    settings: Settings, run_dir: Path, folder: Path, index: BenchIndex, entry: SceneBench, i: int, image: Path, key: str
) -> None:
    """The depth map: a task already created is polled, never created again."""
    client = AtlasDepthClient(key)
    price = settings.pricing.atlas_depth_per_image
    if entry.depth_task is None:
        logger.info(f"Scène {i} : carte de profondeur (Atlas Cloud, {price} $)")
        task = client.submit(client.upload(image))
        entry.depth_task = task
        entry.paid_calls += 1
        entry.usd += price
        entry.asset_usd["depth"] = price
        costs.record(
            "atlascloud",
            price,
            model=ATLAS_MODEL,
            quantity={"images": 1.0},
            request_id=task,
            scene=i,
            settings=settings,
            run_dir=run_dir,
        )
        index.save(folder)
    depth_file = folder / f"scene_{i:02d}_profondeur.png"
    client.download(client.wait(entry.depth_task), depth_file)
    entry.depth_map = depth_file.name
    index.save(folder)


def _variant(
    settings: Settings,
    folder: Path,
    entry: SceneBench,
    name: str,
    i: int,
    seconds: int,
    key_parts: list[str | Path],
    make: Any,
) -> None:
    """Render one video unless an identical one is already there; keep its measures."""
    fps = settings.assembler.fps
    frames = round(seconds * fps)
    target = folder / f"scene_{i:02d}_{name}_{seconds}s.mp4"
    key = _sha(f"{name}|{seconds}|{settings.assembler.resolution}|{fps}|{settings.assembler.max_zoom_step}", *key_parts)
    for old in entry.variants:
        if old.variant == name and old.seconds == seconds and old.key == key and target.is_file():
            return
    start = time.perf_counter()
    make(frames, target)
    elapsed = time.perf_counter() - start
    entry.variants = [v for v in entry.variants if not (v.variant == name and v.seconds == seconds)]
    entry.variants.append(
        VariantResult(
            variant=name,
            seconds=seconds,
            file=target.name,
            key=key,
            frames=frames,
            render_seconds=round(elapsed, 2),
            size_bytes=target.stat().st_size,
        )
    )
    logger.info(f"Scène {i} {name} {seconds} s : {elapsed:.1f} s de rendu, {target.stat().st_size / 1e6:.1f} Mo")


def render_scene_variants(
    settings: Settings, folder: Path, entry: SceneBench, i: int, image: Path, variants: list[str]
) -> None:
    work = folder / ".travail"
    work.mkdir(parents=True, exist_ok=True)

    def path(field: str) -> Path:
        return folder / (getattr(entry, field) or "")

    for seconds in SECONDS:
        if "V0" in variants:
            _variant(
                settings,
                folder,
                entry,
                "V0",
                i,
                seconds,
                [image],
                lambda f, t: render_still(settings, image, f, t, work),
            )
        if "V1" in variants:
            fg = key_out_green(path("gemini_characters"), work / f"scene_{i:02d}_personnages.png")
            _variant(
                settings,
                folder,
                entry,
                "V1",
                i,
                seconds,
                [path("gemini_background"), path("gemini_characters")],
                partial(render_planes, settings, [path("gemini_background"), fg], SHARES_V1),
            )
        if variants_need_depth(variants):
            depth = path("depth_map")
            mid = depth_plane(image, depth, DEPTH_MID, work / f"scene_{i:02d}_milieu.png")
            near = depth_plane(image, depth, DEPTH_NEAR, work / f"scene_{i:02d}_proche.png")
            if "V2" in variants:
                _variant(
                    settings,
                    folder,
                    entry,
                    "V2",
                    i,
                    seconds,
                    [image, depth],
                    partial(render_planes, settings, [image, mid, near], SHARES_V2),
                )
            if "V4" in variants:
                _variant(
                    settings,
                    folder,
                    entry,
                    "V4",
                    i,
                    seconds,
                    [path("gemini_background"), image, depth],
                    partial(
                        render_planes, settings, [path("gemini_background"), mid, near], SHARES_V2, enlarge_far=True
                    ),
                )
        if "V5" in variants:
            chars = key_out_green(path("gemini_characters"), work / f"scene_{i:02d}_personnages.png")
            layers = [path("gemini_clean_background"), chars]
            shares: tuple[float, ...] = SHARES_V5[:2]
            if not entry.foreground_empty:
                layers.append(key_out_green(path("gemini_foreground"), work / f"scene_{i:02d}_premier_plan.png"))
                shares = SHARES_V5
            _variant(
                settings,
                folder,
                entry,
                "V5",
                i,
                seconds,
                [path("gemini_clean_background"), path("gemini_characters"), path("gemini_foreground")],
                partial(render_planes, settings, layers, shares, enlarge_far=True),
            )
        if "V6" in variants:
            chars6 = key_out_green(path("parallax_characters"), work / f"scene_{i:02d}_personnages_v6.png")
            _variant(
                settings,
                folder,
                entry,
                "V6",
                i,
                seconds,
                [path("parallax_background"), path("parallax_characters")],
                partial(render_planes, settings, [path("parallax_background"), chars6], SHARES_V1, enlarge_far=True),
            )


def variants_need_depth(variants: list[str]) -> bool:
    return "V2" in variants or "V4" in variants


def run(
    settings: Settings,
    run_dir: Path,
    scenes: list[int],
    confirmed: bool = False,
    variants: list[str] | None = None,
) -> dict[str, Any]:
    """Print the plan by variant; with ``confirmed`` make the videos and the comparison page.

    Raises:
        ValueError: French message for a missing key frame, a missing key or a bad scene or variant list.
    """
    variants = variants or list(DEFAULT_VARIANTS)
    run_dir = run_dir.resolve()
    if not (run_dir / rs.MANIFEST).is_file():
        raise ValueError(f"Ce dossier n'est pas un run : {run_dir}")
    images = {}
    for i in scenes:
        image = scene_image(run_dir / rs.VISUALS_DIR, i)
        if image is None:
            raise ValueError(
                f"La scène {i} n'a pas d'image clé : choisissez des scènes déjà dessinées (numéros à partir de 0)."
            )
        images[i] = image
    plan = make_plan(settings, run_dir, scenes, variants)
    total = round(sum(line.usd for line in plan), 4)
    print("BANC D'ESSAI PARALLAXE, tour 2 (expérimental, à retirer après décision)")
    for line in plan:
        print(f"  scène {line.scene} :")
        for item in line.items:
            what = f"{item.gemini_images} image(s) Gemini + {item.depth_calls} carte(s) de profondeur"
            detail = what if item.usd else "rien à payer (cache)"
            print(f"    {item.variant} {VARIANTS[item.variant]} : {detail} = {item.usd:.3f} $")
    print(f"  total payant : {total:.3f} $ (jamais renvoyé : un résultat obtenu est gardé dans {BENCH_DIR}/)")
    result: dict[str, Any] = {
        "variants": variants,
        "plan": [
            {"scene": line.scene, "usd": line.usd, "items": [item.__dict__ for item in line.items]} for line in plan
        ],
        "total_usd": total,
        "paid": confirmed,
        "folder": BENCH_DIR,
    }
    if not confirmed:
        print("Rien n'a été payé. Ajoutez --yes pour lancer.")
        return result
    key = _check_keys(settings, plan)
    folder = run_dir / BENCH_DIR
    with run_lock(run_dir, "bench-parallax"):
        folder.mkdir(parents=True, exist_ok=True)
        index = BenchIndex.load(folder)
        for entry in index.scenes.values():
            entry.variants = [v for v in entry.variants if v.variant in VARIANTS]
        index.parameters = {
            "seconds": list(SECONDS),
            "variants": variants,
            "size": settings.assembler.resolution,
            "fps": settings.assembler.fps,
            "max_zoom_step": settings.assembler.max_zoom_step,
            "shares_v1": list(SHARES_V1),
            "shares_v2": list(SHARES_V2),
            "shares_v5": list(SHARES_V5),
            "far_enlarge": FAR_ENLARGE,
            "depth_thresholds": [DEPTH_MID, DEPTH_NEAR],
            "depth_model": ATLAS_MODEL,
            "depth_price_usd": settings.pricing.atlas_depth_per_image,
            "depth_price_date": settings.pricing.atlas_depth_price_date,
        }
        for i in scenes:
            entry = _ensure_assets(settings, run_dir, folder, index, i, images[i], key, variants)
            render_scene_variants(settings, folder, entry, i, images[i], variants)
            index.save(folder)
        write_page(folder, index, scenes, run_dir.name, variants)
    result["measures"] = report(index, scenes, variants)
    print(f"\nVidéos et page de comparaison : {folder / PAGE}")
    for name, row in result["measures"].items():
        by_scene = ", ".join(f"scène {k} {v:.3f} $" for k, v in row["usd_par_scene"].items())
        print(
            f"  {name} : rendu {row['rendu_s']:.1f} s en tout, {row['appels_payants']} appel(s) payant(s), "
            f"{row['usd']:.3f} $ ({by_scene})"
        )
    return result


def report(index: BenchIndex, scenes: list[int], variants: list[str]) -> dict[str, dict[str, Any]]:
    """By variant: FFmpeg render time, paid calls and real cost by scene (the assets it was the first to need)."""
    out: dict[str, dict[str, Any]] = {
        name: {"rendu_s": 0.0, "appels_payants": 0, "usd": 0.0, "usd_par_scene": {}} for name in variants
    }
    for i in scenes:
        entry = index.scenes.get(str(i))
        if entry is None:
            continue
        seen: set[str] = set()
        for name in variants:
            assets = [a for a in NEEDS[name] if a not in seen]
            seen.update(NEEDS[name])
            usd = round(sum(entry.asset_usd.get(a, 0.0) for a in assets), 4)
            row = out[name]
            row["appels_payants"] += sum(1 for a in assets if a in entry.asset_usd)
            row["usd"] = round(row["usd"] + usd, 4)
            row["usd_par_scene"][str(i)] = usd
            row["rendu_s"] += sum(v.render_seconds for v in entry.variants if v.variant == name)
    return out


# ------------------------------------------------------------------ comparison page

_PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Banc d'essai parallaxe</title>
<style>
body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:1rem auto;max-width:1400px;padding:0 1rem;color:#222}
.row{display:flex;flex-wrap:wrap;gap:1rem;margin:1rem 0}
figure{margin:0;width:230px}
video{width:230px;background:#000}
fieldset{border:1px solid #ccc;border-radius:6px;margin:.4rem 0;padding:.4rem}
label{display:block;font-size:.85rem;margin:.2rem 0}
.name{font-weight:bold;color:#a40}
.note{background:#fff4d6;padding:.6rem;border-radius:6px}
textarea{width:100%;height:9rem}
</style></head><body>
<h1>Banc d'essai parallaxe</h1>
<p class="note">Expérimental (#166). Toutes les images et vidéos sont générées par IA ; rien ici n'est à publier.
Les vidéos sont dans un ordre mélangé (toujours le même) et leur nom est caché : jugez d'abord, cliquez ensuite sur
« Révéler les noms ».</p>
@@SCENES@@
<h2>Mon bilan</h2>
<p><button type="button" onclick="summary()">Résumer mes réponses</button></p>
<textarea id="out" readonly></textarea>
<script>
function reveal(button){
  var names = button.parentNode.querySelectorAll('.name');
  for (var i = 0; i < names.length; i++) { names[i].hidden = !names[i].hidden; }
}
function summary(){
  var lines = [], blocks = document.querySelectorAll('fieldset[data-id]');
  for (var i = 0; i < blocks.length; i++) {
    var b = blocks[i], parts = [b.getAttribute('data-id') + ' (' + b.getAttribute('data-name') + ')'];
    var fields = b.querySelectorAll('select, input[type=text]');
    for (var j = 0; j < fields.length; j++) { parts.push(fields[j].getAttribute('data-q') + ' : ' + fields[j].value); }
    lines.push(parts.join(' | '));
  }
  document.getElementById('out').value = lines.join('\\n');
}
</script></body></html>
"""

_QUESTIONS = (
    ("Mouvement lisible et agréable (1 à 5)", "select", ("", "1", "2", "3", "4", "5")),
    ("Défauts visibles : trou, fantôme, bord vert, déformation (où ?)", "text", ()),
    ("Le style 2D est gardé", "select", ("", "oui", "non")),
    ("Je publierais ça", "select", ("", "oui", "non", "avec réserve")),
    ("Le premier plan passe-t-il bien devant les personnages ?", "select", ("", "oui", "non", "sans objet")),
)


def _form(label: str, name: str) -> str:
    fields = []
    for question, kind, options in _QUESTIONS:
        q = html.escape(question, quote=True)
        if kind == "text":
            fields.append(f'<label>{q}<input type="text" data-q="{q}"></label>')
        else:
            opts = "".join(f"<option>{html.escape(o)}</option>" for o in options)
            fields.append(f'<label>{q}<select data-q="{q}">{opts}</select></label>')
    label_attr, name_attr = html.escape(label, quote=True), html.escape(name, quote=True)
    return f'<fieldset data-id="{label_attr}" data-name="{name_attr}">{"".join(fields)}</fieldset>'


def write_page(
    folder: Path, index: BenchIndex, scenes: list[int], run_name: str, variants: list[str] | None = None
) -> Path:
    """``comparaison.html``: per scene and duration, the videos side by side in a fixed shuffled order, names hidden."""
    variants = variants or list(DEFAULT_VARIANTS)
    blocks = []
    for i in scenes:
        entry = index.scenes.get(str(i))
        if entry is None:
            continue
        blocks.append(f"<h2>Scène {i}</h2>")
        for seconds in SECONDS:
            found = [v for v in entry.variants if v.seconds == seconds and v.variant in variants]
            random.Random(f"{run_name}|{i}|{seconds}").shuffle(found)
            figures = []
            for n, v in enumerate(found, start=1):
                label = f"Scène {i}, {seconds} s, vidéo {n}"
                name = f"{v.variant} : {VARIANTS[v.variant]}"
                figures.append(
                    f'<figure><video src="{html.escape(v.file, quote=True)}" controls muted loop playsinline '
                    'preload="metadata"></video>'
                    f'<figcaption>Vidéo {n} <span class="name" hidden>{html.escape(name)} '
                    f"(rendu {v.render_seconds:.1f} s, "
                    f"{v.size_bytes / 1e6:.1f} Mo)</span></figcaption>{_form(label, name)}</figure>"
                )
            blocks.append(
                f'<h3>{seconds} secondes</h3><div class="row">{"".join(figures)}</div>'
                '<p><button type="button" onclick="reveal(this)">Révéler les noms</button></p>'
            )
    page = folder / PAGE
    page.write_text(_PAGE.replace("@@SCENES@@", "\n".join(blocks)), encoding="utf-8")
    return page
