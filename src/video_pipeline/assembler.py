"""Video assembler using FFmpeg."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from loguru import logger

from .config import Settings, resource_path
from .tools import ffmpeg, ffprobe
from .utils import escape_filter_path, probe_duration


class Assembler:
    """Assemble the final video: one clip (or one still with Ken Burns) per scene, captions, music."""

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
        clips: list[Path | None] | None = None,
    ) -> Path:
        """Build the final MP4.

        Args:
            visuals: one image per scene, in order (shown when the scene has no clip).
            durations: how long each image stays on screen, in seconds.
            voice_path: voice-over audio.
            captions_path: ASS subtitles burnt into the video.
            output_path: where to write the MP4.
            music_path: optional background music (looped if too short).
            clips: animated clip of each scene (None for a scene shown as a still).
        """
        clips = clips or [None] * len(visuals)
        if not len(visuals) == len(durations) == len(clips):
            raise ValueError(f"{len(visuals)} visuels pour {len(durations)} durées de scène")
        if not visuals:
            raise ValueError("Aucun visuel à assembler")

        stills_dir = output_path.parent / ".render"
        stills_dir.mkdir(exist_ok=True)
        sources: list[Path] = []
        clip_durations: list[float | None] = []
        for i, (visual, clip) in enumerate(zip(visuals, clips, strict=True)):
            if clip is not None:
                sources.append(clip)
                clip_durations.append(probe_duration(clip))
            else:
                sources.append(self.prepare_still(visual, stills_dir / f"still_{i:02d}.jpg"))
                clip_durations.append(None)
        cmd = self.build_command(sources, durations, voice_path, captions_path, output_path, music_path, clip_durations)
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
        clip_durations: list[float | None] | None = None,
    ) -> list[str]:
        """Return the full FFmpeg command line (exposed for tests).

        ``clip_durations[i]`` is the length of scene ``i``'s clip, or None when
        ``visuals[i]`` is a still image.
        """
        fps = self.settings.assembler.fps
        has_music = music_path is not None and music_path.exists()
        clip_durations = clip_durations or [None] * len(visuals)

        cmd = [ffmpeg(), "-y", "-i", str(voice_path)]
        for visual, duration, clip_duration in zip(visuals, durations, clip_durations, strict=True):
            if clip_duration is not None:
                cmd += ["-i", str(visual)]
                continue
            # -t bounds each looped image: without it the first image never ends
            # and concat would show it for the whole video.
            cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.3f}", "-i", str(visual)]
        if has_music:
            cmd += ["-stream_loop", "-1", "-i", str(music_path)]

        cmd += [
            "-filter_complex",
            self._build_filter_complex(durations, captions_path, has_music, clip_durations),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-r",
            str(fps),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-t",
            f"{sum(durations):.3f}",
            str(output_path),
        ]
        return cmd

    def canvas_size(self) -> tuple[int, int]:
        """Size of the prepared stills: 2x the video when Ken Burns is on (avoids jitter)."""
        width, height = self.settings.assembler.size
        return (2 * width, 2 * height) if self.settings.assembler.ken_burns else (width, height)

    def still_filter(self, image_width: int, image_height: int) -> str:
        """Filter that turns a source image into a full-screen vertical still."""
        cw, ch = self.canvas_size()
        cover = f"scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch}"
        fit = self.settings.visuals.fit
        ratio = image_width / max(image_height, 1)
        if fit == "cover" or (fit == "auto" and ratio <= self.settings.visuals.blur_above_ratio):
            return cover
        # Whole image centred over a blurred, darkened copy of itself.
        sw, sh = cw // 8, ch // 8
        return (
            f"split[a][b];"
            f"[a]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},boxblur=8:2,"
            f"scale={cw}:{ch},eq=brightness=-0.12[bg];"
            f"[b]scale={cw}:{ch}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
        )

    def prepare_still(self, source: Path, target: Path) -> Path:
        """Render ``source`` once at the canvas size, so the video graph stays light."""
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
                str(source),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        stream = json.loads(probe.stdout)["streams"][0]
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-y",
                "-i",
                str(source),
                "-vf",
                self.still_filter(stream["width"], stream["height"]),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(target),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return target

    def _scene_filter(self, index: int, duration: float) -> str:
        """Video filter chain for one still image."""
        cfg = self.settings.assembler
        width, height = cfg.size
        if not cfg.ken_burns:
            return (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,fps={cfg.fps},format=yuv420p"
            )
        # Ken Burns on the 2x still (zoompan rounds positions to whole pixels:
        # a larger canvas keeps the motion smooth), zooming in on even scenes
        # and out on odd ones.
        frames = max(1, round(duration * cfg.fps))
        zoom = cfg.ken_burns_zoom
        progress = f"on/{frames}"
        z = f"1+{zoom}*{progress}" if index % 2 == 0 else f"{1 + zoom}-{zoom}*{progress}"
        return (
            f"scale={2 * width}:{2 * height},"
            f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={cfg.fps},"
            "setsar=1,format=yuv420p"
        )

    def _clip_filter(self, duration: float, clip_duration: float) -> str:
        """Video filter chain for one clip: fill the screen, fit the scene's duration.

        A clip longer than its scene is cut; a shorter one is slowed down (to
        ``clips.min_speed`` at most), then its last frame is held.
        """
        cfg = self.settings.assembler
        width, height = cfg.size
        stretch = min(max(1.0, duration / max(clip_duration, 0.01)), 1 / self.settings.clips.min_speed)
        return (
            f"setpts={stretch:.4f}*(PTS-STARTPTS),"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,"
            f"fps={cfg.fps},tpad=stop_mode=clone:stop_duration={duration:.3f},"
            f"trim=duration={duration:.3f},setpts=PTS-STARTPTS,format=yuv420p"
        )

    def _build_filter_complex(
        self,
        durations: list[float],
        captions_path: Path,
        has_music: bool,
        clip_durations: list[float | None] | None = None,
    ) -> str:
        n = len(durations)
        voice_volume = self.settings.assembler.voice_volume
        music_volume = self.settings.assembler.music_volume
        clip_durations = clip_durations or [None] * n

        filters = []
        for i, (d, clip_duration) in enumerate(zip(durations, clip_durations, strict=True)):
            chain = self._scene_filter(i, d) if clip_duration is None else self._clip_filter(d, clip_duration)
            filters.append(f"[{i + 1}:v]{chain}[v{i}]")
        concat_inputs = "".join(f"[v{i}]" for i in range(n))
        filters.append(f"{concat_inputs}concat=n={n}:v=1:a=0[base]")

        subtitles = f"ass=filename={escape_filter_path(captions_path)}"
        fonts_dir = resource_path(self.settings.captions.fonts_dir)
        if fonts_dir.is_dir():
            subtitles += f":fontsdir={escape_filter_path(fonts_dir)}"
        filters.append(f"[base]{subtitles}[vout]")

        if has_music:
            # normalize=0: otherwise amix divides every input by the number of inputs
            # and the voice ends up about twice as quiet.
            filters.append(f"[0:a]volume={voice_volume}[voice]")
            filters.append(f"[{n + 1}:a]volume={music_volume}[music]")
            filters.append("[voice][music]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            filters.append(f"[0:a]volume={voice_volume}[aout]")

        return ";".join(filters)
