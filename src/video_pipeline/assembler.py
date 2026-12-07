"""Video assembler using FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path

from loguru import logger

from .config import Settings
from .utils import escape_filter_path


def split_duration(texts: list[str], total: float, minimum: float = 1.0) -> list[float]:
    """Split ``total`` seconds between scenes, proportionally to their text length.

    Used when real per-scene timings are not known. Every scene gets at least
    ``minimum`` seconds (when possible) and the durations always sum to ``total``.
    """
    if not texts:
        return []
    weights = [max(len(t.strip()), 1) for t in texts]
    floor = min(minimum, total / len(texts))
    remaining = total - floor * len(texts)
    total_weight = sum(weights)
    durations = [floor + remaining * w / total_weight for w in weights]
    durations[-1] = total - sum(durations[:-1])
    return durations


class Assembler:
    """Assemble final video with FFmpeg (one still per scene + captions + music)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def assemble(
        self,
        visuals: list[Path],
        durations: list[float],
        voice_path: Path,
        captions_path: Path,
        output_path: Path,
        music_path: Path | None = None,
    ) -> Path:
        """Build the final MP4.

        Args:
            visuals: one image per scene, in order.
            durations: how long each image stays on screen, in seconds.
            voice_path: voice-over audio.
            captions_path: ASS subtitles burnt into the video.
            output_path: where to write the MP4.
            music_path: optional background music (looped if too short).
        """
        if len(visuals) != len(durations):
            raise ValueError(f"{len(visuals)} visuels pour {len(durations)} durées de scène")
        if not visuals:
            raise ValueError("Aucun visuel à assembler")

        cmd = self.build_command(visuals, durations, voice_path, captions_path, output_path, music_path)
        logger.info("Starting FFmpeg assembly")
        logger.debug(f"FFmpeg command: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error(f"FFmpeg failed: {result.stderr[-3000:]}")
            raise RuntimeError("FFmpeg assembly failed")

        logger.info(f"Final video saved to {output_path}")
        return output_path

    def build_command(
        self,
        visuals: list[Path],
        durations: list[float],
        voice_path: Path,
        captions_path: Path,
        output_path: Path,
        music_path: Path | None = None,
    ) -> list[str]:
        """Return the full FFmpeg command line (exposed for tests)."""
        fps = self.settings.assembler.fps
        has_music = music_path is not None and music_path.exists()

        cmd = ["ffmpeg", "-y", "-i", str(voice_path)]
        for visual, duration in zip(visuals, durations):
            # -t bounds each looped image: without it the first image never ends
            # and concat would show it for the whole video.
            cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.3f}", "-i", str(visual)]
        if has_music:
            cmd += ["-stream_loop", "-1", "-i", str(music_path)]

        cmd += [
            "-filter_complex", self._build_filter_complex(len(visuals), captions_path, has_music),
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "20",
            "-r", str(fps),
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-t", f"{sum(durations):.3f}",
            str(output_path),
        ]
        return cmd

    def _build_filter_complex(self, n: int, captions_path: Path, has_music: bool) -> str:
        width, height = self.settings.assembler.size
        fps = self.settings.assembler.fps
        voice_volume = self.settings.assembler.voice_volume
        music_volume = self.settings.assembler.music_volume

        filters = [
            f"[{i + 1}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p[v{i}]"
            for i in range(n)
        ]
        concat_inputs = "".join(f"[v{i}]" for i in range(n))
        filters.append(f"{concat_inputs}concat=n={n}:v=1:a=0[base]")
        filters.append(f"[base]ass=filename={escape_filter_path(captions_path)}[vout]")

        if has_music:
            # normalize=0: otherwise amix divides every input by the number of inputs
            # and the voice ends up about twice as quiet.
            filters.append(f"[0:a]volume={voice_volume}[voice]")
            filters.append(f"[{n + 1}:a]volume={music_volume}[music]")
            filters.append("[voice][music]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            filters.append(f"[0:a]volume={voice_volume}[aout]")

        return ";".join(filters)
