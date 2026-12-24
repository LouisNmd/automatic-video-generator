"""Render a short demo of the punchy edit (ticket #82), without any API or key.

Six solid-colour scenes with a number, a tone as voice, a key word on two scenes, a white flash on scene 4 (the
turn) and a music bed: enough to *see and hear* the punch-in, the camera moves, the coloured
key word, the flash and the ducking. Usage::

    python scripts/demo_edit.py [demo.mp4]

CI runs it and publishes ``demo.mp4`` as an artifact of the pull request; the render time is printed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.montage.captions import CaptionsGenerator
from video_pipeline.engines.montage.effects import build_effects
from video_pipeline.engines.montage.scene_render import assemble_from_segments

TEXTS = [
    "Il perd tout en une nuit.",
    "Personne ne l'avait vu venir.",
    "Pourtant, tout était écrit.",
    "Soudain, la porte s'ouvre.",
    "Et là, tout bascule.",
    "Le mot de la fin reste le même.",
]
COLORS = ["0x3b5b92", "0x7a3b6e", "0x2f7a5a", "0xa05a2c", "0x8a2f3b", "0x3b3b3b"]
KEY_WORDS = {2: "écrit", 3: "Soudain"}
SCENE_SECONDS = 3.2


def _run(*args: str) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", *args], check=True)


def main(output: Path) -> None:
    settings = Settings()
    settings.assembler.ken_burns = True
    work = Path(tempfile.mkdtemp(prefix="demo_edit_"))
    width, height = settings.assembler.size

    images = []
    for index, color in enumerate(COLORS):
        path = work / f"scene_{index:02d}.png"
        _run(
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}", "-vf",
            "drawbox=x=iw/4:y=ih/4:w=iw/2:h=ih/2:color=white@0.25:t=fill,"
            "drawgrid=w=iw/6:h=ih/8:t=2:c=white@0.2",
            "-frames:v", "1", str(path),
        )  # fmt: skip
        images.append(path)

    scenes, start = [], 0.0
    for index, text in enumerate(TEXTS):
        words = text.split()
        step = (SCENE_SECONDS - 0.4) / len(words)
        scenes.append(
            SceneTiming(
                index=index,
                text=text,
                audio_path="",
                start=start,
                duration=SCENE_SECONDS,
                words=[
                    WordTiming(text=w, start=start + 0.2 + n * step, end=start + 0.2 + (n + 0.8) * step)
                    for n, w in enumerate(words)
                ],
            )
        )
        start += SCENE_SECONDS
    timeline = Timeline(voice_engine="demo", scenes=scenes)
    total = start

    voice, music = work / "voice.mp3", work / "music.mp3"
    _run("-f", "lavfi", "-i", f"sine=f=220:d={total}", "-af", "volume=0.4", str(voice))
    _run("-f", "lavfi", "-i", f"sine=f=330:d={total}", "-af", "volume=0.6", str(music))

    raw = [
        {"text": text, "beat": "turn" if index == 4 else "context", "emphasis": KEY_WORDS.get(index)}
        for index, text in enumerate(TEXTS)
    ]
    options = AssemblyOptions(flash_scenes=[4])
    for warning in build_effects(settings, timeline, raw, options).warnings:
        print(f"Montage : {warning}")

    # A run of its own, assembled from its segments as the app does it.
    run = work / "run"
    (run / rs.VISUALS_DIR).mkdir(parents=True)
    for index, image in enumerate(images):
        shutil.copyfile(image, run / rs.VISUALS_DIR / f"scene_{index:02d}.png")
    shutil.copyfile(voice, run / rs.VOICE)
    timeline.save(run / rs.TIMELINE)
    (run / rs.SCRIPT).write_text(json.dumps({"title": "démo", "scenes": raw}), encoding="utf-8")
    options.save(run)
    CaptionsGenerator(settings).generate(timeline, run / rs.CAPTIONS, raw)
    settings.clips.enabled = False
    started = time.monotonic()
    assemble_from_segments(settings, run, output.resolve(), music)
    print(f"Rendu : {time.monotonic() - started:.1f} s pour {total:.1f} s de vidéo -> {output}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "demo.mp4"))
