"""Prototype « Objet éclairé » (#280) : un objet au centre, une source de lumière hors champ, une lumière animée.

Exploration hors application et hors CI : rien ici n'est importé par ``video_pipeline``. Une image en entrée, un MP4
par variante en sortie, avec les réglages d'encodage des segments du moteur 2D. Aucun appel réseau,
aucun dessin demandé à Gemini : les images sont les vôtres.

Usage :
    python scripts/proto_lit_object.py IMAGE [IMAGE...] --out sortie
    python scripts/proto_lit_object.py bougie.png --lumiere 0,0.35 --amplitude 1.5
    python scripts/proto_lit_object.py casque.png --description "a grassy hillside at midday"

Every effect is a pure function of the time with fixed seeds (two runs give the same files). Frames stay ``uint8``;
masks are computed at a quarter of the size and enlarged.
"""

from __future__ import annotations

import argparse
import math
import resource
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from video_pipeline.motion2d.ambience import dust_motes, flick, is_daytime
from video_pipeline.motion2d.layer import Image
from video_pipeline.motion2d.table import CANVAS, cover
from video_pipeline.scene_render import SEGMENT_CRF, SEGMENT_PRESET
from video_pipeline.tools import ffmpeg

Effect = Callable[[Image, float], Image]
Mask = NDArray[np.float32]

W, H = CANVAS.width, CANVAS.height
QW, QH = W // 4, H // 4
TAU = 2 * math.pi
#: Warm tint of the light (BGR share of the added brightness).
WARM = (0.60, 0.85, 1.0)


def load(path: Path) -> Image:
    """The picture as a 1080 × 1920 BGR frame (cover, centred)."""
    data = np.fromfile(path, dtype=np.uint8) if path.is_file() else np.empty(0, np.uint8)
    picture = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if picture is None:
        raise ValueError(f"Image illisible : {path}. Donnez un fichier PNG ou JPG existant.")
    scale = cover(picture.shape, 1.0)
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    big = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=interpolation)
    x, y = (big.shape[1] - W) // 2, (big.shape[0] - H) // 2
    return np.ascontiguousarray(big[y : y + H, x : x + W], dtype=np.uint8)


def find_light(img: Image) -> tuple[float, float, bool]:
    """Where the off-screen source probably is (relative x, y), and whether the picture really says so.

    The brightest paint pulls a centroid away from the middle; that direction is prolonged to the edge of the frame.
    """
    gray = cv2.cvtColor(cv2.resize(img, (QW, QH), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    weight = (cv2.GaussianBlur(gray, (0, 0), 9).astype(np.float32) / 255.0) ** 4
    total = float(weight.sum())
    if total <= 0:
        return 0.0, 0.25, False
    ys, xs = np.mgrid[0:QH, 0:QW]
    dx = float((weight * xs).sum()) / total / QW - 0.5
    dy = float((weight * ys).sum()) / total / QH - 0.5
    reach = max(abs(dx), abs(dy))
    if reach < 0.02:
        return 0.0, 0.25, False
    return 0.5 + 0.5 * dx / reach, 0.5 + 0.5 * dy / reach, True


def halo_small(x: float, y: float) -> Mask:
    """Soft radial light (0 to 1) from the source, at a quarter of the size."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    distance = np.hypot(xs - x * QW, ys - y * QH) / (0.95 * QW)
    return np.asarray(np.exp(-(distance**2)), dtype=np.float32)


def enlarge(small: Mask) -> Image:
    """A quarter-size 0-1 mask as a full-size 3-channel ``uint8`` mask."""
    full = cv2.resize(np.clip(small * 255, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
    return np.asarray(cv2.cvtColor(full, cv2.COLOR_GRAY2BGR), dtype=np.uint8)


def flame(img: Image, light: tuple[float, float], amp: float, duration: float) -> Effect:
    """V1: the halo pulses like a flame, the brightest paint follows."""
    bright = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (QW, QH), interpolation=cv2.INTER_AREA)
    bright = np.clip((cv2.GaussianBlur(bright, (0, 0), 3).astype(np.float32) - 90) / 130, 0, 1)
    halo = halo_small(*light)
    mask = np.clip(halo * (0.55 + 0.45 * bright) * 1.25, 0, 1)
    lit = cv2.multiply(img, enlarge(mask), scale=1 / 255.0)
    boost = cv2.merge([cv2.convertScaleAbs(lit[..., c], alpha=share) for c, share in enumerate(WARM)])
    strength = 0.16 * amp

    def apply(frame: Image, t: float) -> Image:
        return np.asarray(cv2.addWeighted(frame, 1.0, boost, strength * flick(t), 0), dtype=np.uint8)

    return apply


def sweep(img: Image, light: tuple[float, float], amp: float, duration: float) -> Effect:
    """V2: the halo moves slowly sideways, a theatre spot that hesitates. One full swing: the video loops."""
    halo = np.clip(halo_small(*light) * 255, 0, 255).astype(np.uint8)
    travel = 0.045 * amp * QW
    strength = min(0.6, 0.24 * amp)

    def apply(frame: Image, t: float) -> Image:
        dx = travel * math.sin(TAU * t / duration)
        move = np.array([[1, 0, dx], [0, 1, 0]], np.float32)
        moved = cv2.warpAffine(halo, move, (QW, QH), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        lit = cv2.cvtColor(cv2.resize(moved, (W, H), interpolation=cv2.INTER_LINEAR), cv2.COLOR_GRAY2BGR)
        base = cv2.convertScaleAbs(frame, alpha=1 - strength / 2)
        return np.asarray(cv2.add(base, cv2.multiply(frame, lit, scale=strength / 255.0)), dtype=np.uint8)

    return apply


def dust(img: Image, light: tuple[float, float], amp: float, duration: float) -> Effect:
    """V3: specks of dust, seen only where the light falls."""
    beam = np.asarray(cv2.resize(halo_small(*light), (W, H)), dtype=np.float32)
    strength = min(1.0, 0.75 * amp)

    def apply(frame: Image, t: float) -> Image:
        specks = dust_motes((H, W), beam, t)
        layer = cv2.merge([cv2.convertScaleAbs(specks, alpha=strength * share) for share in WARM])
        return np.asarray(cv2.add(frame, layer), dtype=np.uint8)

    return apply


def cloud(img: Image, light: tuple[float, float], amp: float, duration: float) -> Effect:
    """V4: the soft shadow of a cloud crosses the picture (daytime, outdoors)."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    along = xs + 0.35 * ys
    sigma = 0.45 * QW
    start, end = -1.4 * sigma, float(along.max()) + 1.4 * sigma
    strength = min(0.6, 0.22 * amp)

    def apply(frame: Image, t: float) -> Image:
        centre = start + (end - start) * t / duration
        band = np.asarray(np.exp(-(((along - centre) / sigma) ** 2)), dtype=np.float32)
        shade = cv2.multiply(frame, enlarge(band), scale=strength / 255.0)
        return np.asarray(cv2.subtract(frame, shade), dtype=np.uint8)

    return apply


def breathing(img: Image, light: tuple[float, float], amp: float, duration: float) -> Effect:
    """V5: a vignette that darkens the edges a little more, a little less."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    radius = np.hypot((xs / QW - 0.5) * 2, (ys / QH - 0.5) * 2) / math.sqrt(2)
    edges = enlarge(np.asarray(np.clip((radius - 0.25) / 0.75, 0, 1), dtype=np.float32))
    dark = cv2.multiply(img, edges, scale=1 / 255.0)

    def apply(frame: Image, t: float) -> Image:
        depth = 0.22 + 0.09 * amp * math.sin(TAU * 2 * t / duration)
        return np.asarray(cv2.addWeighted(frame, 1.0, dark, -depth, 0), dtype=np.uint8)

    return apply


EFFECTS = {"flamme": flame, "balayage": sweep, "poussiere": dust, "nuage": cloud, "respiration": breathing}
#: The combinations worth a look: a candle with its dust, an outdoor day, a spot with dust.
VARIANTS: dict[str, tuple[str, ...]] = {
    "V1-flamme": ("flamme",),
    "V2-balayage": ("balayage",),
    "V3-poussiere": ("poussiere",),
    "V4-nuage": ("nuage",),
    "V5-respiration": ("respiration",),
    "V1+V3": ("flamme", "poussiere"),
    "V2+V3": ("balayage", "poussiere"),
    "V4+V5": ("nuage", "respiration"),
}


def encoder(target: Path, fps: int) -> subprocess.Popen[bytes]:
    """FFmpeg reading raw frames, with the settings of the engine's segments, on **one thread**.

    With several threads x264 did not give the same file twice from identical frames when the brightness pulses
    (measured on Linux with the V1 variant), and two runs must give the same pixels.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg(), "-v", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", SEGMENT_PRESET, "-crf", str(SEGMENT_CRF), "-threads", "1",
        "-pix_fmt", "yuv420p", "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
        str(target),
    ]  # fmt: skip
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def render(
    img: Image, names: tuple[str, ...], light: tuple[float, float], amp: float, target: Path, seconds: float, fps: int
) -> tuple[float, float]:
    """Write one variant; returns (milliseconds of effects per frame, seconds for the whole file)."""
    begin = time.perf_counter()
    effects = [EFFECTS[name](img, light, amp, seconds) for name in names]
    frames = round(seconds * fps)
    spent = 0.0
    process = encoder(target, fps)
    assert process.stdin is not None
    with process.stdin as pipe:
        for i in range(frames):
            start = time.perf_counter()
            frame = img
            for effect in effects:
                frame = effect(frame, i / fps)
            spent += time.perf_counter() - start
            pipe.write(frame.tobytes())
    if process.wait() != 0:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg n'a pas pu écrire {target.name}.")
    return 1000 * spent / frames, time.perf_counter() - begin


def peak_memory_mb(who: int) -> float:
    """Peak resident memory: ``ru_maxrss`` is in bytes on macOS and in kilobytes on Linux."""
    peak = resource.getrusage(who).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def relative_position(text: str) -> tuple[float, float] | None:
    if text == "auto":
        return None
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("Position attendue : « auto » ou « x,y », par exemple 0,0.35.") from None
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise argparse.ArgumentTypeError("x et y sont des parts de l'image, entre 0 et 1.")
    return x, y


def main() -> None:
    parser = argparse.ArgumentParser(description="Prototype « Objet éclairé » (#280) : un MP4 par variante.")
    parser.add_argument("images", nargs="+", type=Path, help="Une ou plusieurs images (objet au centre).")
    parser.add_argument("--out", type=Path, default=Path("proto-objet"), help="Dossier de sortie.")
    parser.add_argument("--lumiere", type=relative_position, default=None, help="« auto » (défaut) ou « x,y » (0 à 1).")
    parser.add_argument("--amplitude", type=float, default=1.0, help="Force des effets (1 = réglage de base).")
    parser.add_argument("--duree", type=float, default=6.0, help="Durée en secondes (6 par défaut).")
    parser.add_argument("--fps", type=int, default=30, help="Images par seconde (30 par défaut).")
    parser.add_argument("--description", default="", help="Description du décor en anglais : de jour, pas de flamme.")
    parser.add_argument("--variante", action="append", choices=list(VARIANTS), help="Seulement cette variante.")
    args = parser.parse_args()
    if args.duree <= 0 or args.fps <= 0 or args.amplitude < 0:
        parser.error("La durée et la cadence sont positives, l'amplitude n'est pas négative.")

    daytime = is_daytime(args.description)
    report = [
        "| Image | Variante | Effets (ms/image) | Fichier entier (s) |",
        "|---|---|---|---|",
    ]
    for path in args.images:
        try:
            img = load(path)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        if args.lumiere is None:
            x, y, sure = find_light(img)
            if not sure:
                print(f"{path.name} : côté éclairé peu net, lumière supposée à gauche. Précisez --lumiere x,y.")
        else:
            x, y = args.lumiere
        print(f"{path.name} : lumière en x={x:.2f}, y={y:.2f}")
        folder = args.out / path.stem
        for name in args.variante or VARIANTS:
            if daytime and "flamme" in VARIANTS[name]:
                print(f"  {name} : ignorée, un décor de jour ne scintille pas.")
                continue
            per_frame, total = render(
                img, VARIANTS[name], (x, y), args.amplitude, folder / f"{name}.mp4", args.duree, args.fps
            )
            print(f"  {name} : {per_frame:.0f} ms par image d'effets, {total:.1f} s en tout")
            report.append(f"| {path.name} | {name} | {per_frame:.0f} | {total:.1f} |")
    report.append("")
    report.append(
        f"Mémoire maximale : {peak_memory_mb(resource.RUSAGE_SELF):.0f} Mo (Python), "
        f"{peak_memory_mb(resource.RUSAGE_CHILDREN):.0f} Mo (FFmpeg)."
    )
    print(report[-1])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "mesures.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Vidéos et mesures dans {args.out}/")


if __name__ == "__main__":
    main()
