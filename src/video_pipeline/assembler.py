"""Video assembler using FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path

from loguru import logger

from .config import Settings


class Assembler:
    """Assemble final video with FFmpeg (Ken Burns + captions + music)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def assemble(
        self,
        visuals: list[Path],
        voice_path: Path,
        captions_path: Path,
        output_path: Path,
        music_path: Path | None = None,
    ) -> Path:
        """Build the final MP4."""
        logger.info("Starting FFmpeg assembly")
        # For simplicity in v1: use a basic zoom + concat approach
        # Production would use complex filtergraph for per-scene Ken Burns
        filter_complex = self._build_filter_complex(visuals, voice_path, captions_path, music_path)

        cmd = [
            "ffmpeg",
            "-y",
            "-i", str(voice_path),
        ]
        for vis in visuals:
            cmd.extend(["-loop", "1", "-i", str(vis)])

        if music_path and music_path.exists():
            cmd.extend(["-i", str(music_path)])

        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            str(output_path),
        ])

        logger.debug(f"FFmpeg command: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error(f"FFmpeg failed: {result.stderr}")
            raise RuntimeError("FFmpeg assembly failed")

        logger.info(f"Final video saved to {output_path}")
        return output_path

    def _build_filter_complex(
        self,
        visuals: list[Path],
        voice_path: Path,
        captions_path: Path,
        music_path: Path | None,
    ) -> str:
        """Build a basic filter graph. Extend this for advanced Ken Burns."""
        # Placeholder: simple scale + fade between images
        # TODO: implement proper Ken Burns per scene based on duration
        n = len(visuals)
        filters = []
        for i in range(n):
            filters.append(f"[{i+1}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[v{i}]")

        # Concat
        concat_inputs = "".join(f"[v{i}]" for i in range(n))
        filters.append(f"{concat_inputs}concat=n={n}:v=1:a=0[base]")

        # Burn-in subtitles
        filters.append(f"[base]ass={captions_path}[vout]")

        # Audio: voice + optional music
        if music_path:
            filters.append(
                f"[0:a]volume={self.settings.assembler.voice_volume}[voice];"
                f"[{n+1}:a]volume={self.settings.assembler.music_volume}[music];"
                f"[voice][music]amix=inputs=2:duration=first[aout]"
            )
        else:
            filters.append(f"[0:a]volume={self.settings.assembler.voice_volume}[aout]")

        return ";".join(filters)
