"""Video assembler using FFmpeg."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from loguru import logger

from .config import Settings, resource_path
from .effects import RISER_FILE_SECONDS, SFX_KINDS, Effects, SceneEffects, sfx_path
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
        effects: Effects | None = None,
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
            effects: key-word impacts, flashes and sounds (:func:`effects.build_effects`); None = only the cuts'
                punch-in. No effect changes the duration of a scene nor the instant of a cut.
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
        cmd = self.build_command(
            sources, durations, voice_path, captions_path, output_path, music_path, clip_durations, effects
        )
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
        effects: Effects | None = None,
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
        sound_files = self._sound_files(effects)
        for path in sound_files.values():
            cmd += ["-i", str(path)]

        cmd += [
            "-filter_complex",
            self._build_filter_complex(durations, captions_path, has_music, clip_durations, effects, sound_files),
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

    # ------------------------------------------------------------------ video, inside each scene

    def _pulse_terms(self, index: int, fx: SceneEffects | None) -> str | None:
        """Zoom added on top of the scene's own motion (to be read as ``1+terms``): the punch-in of the cut, then
        the impact of the key word. ``on`` is the frame of the scene, so nothing here depends on other scenes."""
        cfg = self.settings.assembler
        terms: list[str] = []
        punch = cfg.punch_in
        if punch.enabled and index > 0 and punch.frames > 0 and punch.zoom > 0:
            # Starts at +zoom and goes back to the normal scale, fast then damped (ease-out).
            terms.append(f"if(lt(on,{punch.frames}),{punch.zoom}*pow(1-on/{punch.frames},2),0)")
        impact = cfg.impact
        if impact.enabled and fx is not None and fx.impact_frame is not None and impact.zoom > 0:
            k, up, down = fx.impact_frame, max(1, impact.frames_in), max(1, impact.frames_out)
            terms.append(
                f"if(between(on,{k},{k + up + down - 1}),"
                f"{impact.zoom}*if(lt(on,{k + up}),(on-{k})/{up},({k + up + down}-on)/{down}),0)"
            )
        return "+".join(terms) or None

    def _flash(self, fx: SceneEffects | None) -> str:
        """White frames fading out at the start of the scene (inside it: its length never changes)."""
        if fx is None or not fx.flash or self.settings.assembler.flash.frames <= 0:
            return ""
        return f",fade=type=in:start_frame=0:nb_frames={self.settings.assembler.flash.frames}:color=white"

    def _zoompan(self, z: str, x: str, y: str) -> str:
        cfg = self.settings.assembler
        width, height = cfg.size
        return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={width}x{height}:fps={cfg.fps}"

    def _scene_filter(self, index: int, duration: float, fx: SceneEffects | None = None) -> str:
        """Video filter chain for one still image."""
        cfg = self.settings.assembler
        width, height = cfg.size
        pulses = self._pulse_terms(index, fx)
        centred = ("iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)")
        if not cfg.ken_burns:
            plain = (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,fps={cfg.fps}"
            )
            if pulses:
                plain += "," + self._zoompan(f"1+{pulses}", *centred) + ",setsar=1"
            return f"{plain}{self._flash(fx)},format=yuv420p"
        # Ken Burns on the 2x still (zoompan rounds positions to whole pixels: a larger canvas keeps the motion
        # smooth). The camera move follows a fixed sequence (in, out, left, right…) and is strongest at the start
        # of the scene (ease-out). The cut's pulses multiply it, so there is no jump at the join.
        frames = max(1, round(duration * cfg.fps))
        zoom = cfg.ken_burns_zoom
        moves = cfg.ken_burns_moves or ["in"]
        move = moves[index % len(moves)]
        eased = f"(1-pow(1-on/{frames},2))"
        x, y = centred
        if move == "in":
            base = f"1+{zoom}*{eased}"
        elif move == "out":
            base = f"1+{zoom}*(1-{eased})"
        else:
            # A light pan at a fixed zoom, from one edge to the other without leaving the image.
            base = f"1+{zoom * 0.6:.4f}"
            span = "(iw-iw/zoom)"
            x = f"{span}*{eased}" if move == "right" else f"{span}*(1-{eased})"
        z = f"({base})*(1+{pulses})" if pulses else base
        return f"scale={2 * width}:{2 * height},{self._zoompan(z, x, y)},setsar=1{self._flash(fx)},format=yuv420p"

    def _clip_filter(
        self, duration: float, clip_duration: float, index: int = 0, fx: SceneEffects | None = None
    ) -> str:
        """Video filter chain for one clip: fill the screen, fit the scene's duration.

        A clip longer than its scene is cut; a shorter one is slowed down (to
        ``clips.min_speed`` at most), then its last frame is held. The cut's punch-in and the key-word impact are
        applied after this fitting; a clip gets no Ken Burns.
        """
        cfg = self.settings.assembler
        width, height = cfg.size
        stretch = min(max(1.0, duration / max(clip_duration, 0.01)), 1 / self.settings.clips.min_speed)
        pulses = self._pulse_terms(index, fx)
        motion = ""
        if pulses:
            motion = "," + self._zoompan(f"1+{pulses}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)") + ",setsar=1"
        return (
            f"setpts={stretch:.4f}*(PTS-STARTPTS),"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,"
            f"fps={cfg.fps},tpad=stop_mode=clone:stop_duration={duration:.3f},"
            f"trim=duration={duration:.3f},setpts=PTS-STARTPTS{motion}{self._flash(fx)},format=yuv420p"
        )

    # ------------------------------------------------------------------ sound

    @staticmethod
    def _sound_files(effects: Effects | None) -> dict[str, Path]:
        """The sound files needed by the sounds of ``effects`` (kind → file); a missing file drops its sounds."""
        if effects is None:
            return {}
        wanted = {sound.kind for sound in effects.sounds}
        files: dict[str, Path] = {}
        for kind in SFX_KINDS:
            if kind not in wanted:
                continue
            path = sfx_path(kind)
            if path is None:
                logger.warning(f"Son « {kind} » introuvable (assets/sfx/{kind}.wav) : ces sons sont ignorés")
            else:
                files[kind] = path
        return files

    def _sound_filters(
        self, effects: Effects | None, sound_files: dict[str, Path], first_input: int
    ) -> tuple[list[str], str | None]:
        """Filters placing every sound at its instant, and the label of their mix (None without any sound)."""
        if effects is None or not sound_files:
            return [], None
        cfg = self.settings.assembler.sfx
        volumes = {"whoosh": cfg.whoosh_volume, "impact": cfg.impact_volume, "riser": cfg.riser_volume}
        filters: list[str] = []
        placed: list[str] = []
        for offset, (kind, _path) in enumerate(sound_files.items()):
            sounds = [sound for sound in effects.sounds if sound.kind == kind]
            source = f"{first_input + offset}:a"
            labels = [f"{kind}{n}" for n in range(len(sounds))]
            if len(sounds) == 1:
                filters.append(f"[{source}]anull[{labels[0]}_raw]")
            else:
                outputs = "".join(f"[{label}_raw]" for label in labels)
                filters.append(f"[{source}]asplit={len(sounds)}{outputs}")
            for label, sound in zip(labels, sounds, strict=True):
                cut = ""
                if kind == "riser" and sound.length < RISER_FILE_SECONDS:
                    # Shortened: keep the end of the riser, which must still finish on the cut.
                    cut = f"atrim=start={RISER_FILE_SECONDS - sound.length:.3f},asetpts=PTS-STARTPTS,"
                delay = round(max(0.0, sound.start) * 1000)
                filters.append(f"[{label}_raw]{cut}adelay={delay}:all=1,volume={volumes[kind]}[{label}]")
                placed.append(f"[{label}]")
        if len(placed) == 1:
            filters.append(f"{placed[0]}anull[sfx]")
        else:
            filters.append(f"{''.join(placed)}amix=inputs={len(placed)}:duration=longest:normalize=0[sfx]")
        return filters, "sfx"

    def _build_filter_complex(
        self,
        durations: list[float],
        captions_path: Path,
        has_music: bool,
        clip_durations: list[float | None] | None = None,
        effects: Effects | None = None,
        sound_files: dict[str, Path] | None = None,
    ) -> str:
        n = len(durations)
        cfg = self.settings.assembler
        voice_volume = cfg.voice_volume
        music_volume = cfg.music_volume
        clip_durations = clip_durations or [None] * n
        sound_files = sound_files or {}

        filters = []
        for i, (d, clip_duration) in enumerate(zip(durations, clip_durations, strict=True)):
            fx = effects.scenes[i] if effects is not None and i < len(effects.scenes) else None
            chain = (
                self._scene_filter(i, d, fx) if clip_duration is None else self._clip_filter(d, clip_duration, i, fx)
            )
            filters.append(f"[{i + 1}:v]{chain}[v{i}]")
        concat_inputs = "".join(f"[v{i}]" for i in range(n))
        filters.append(f"{concat_inputs}concat=n={n}:v=1:a=0[base]")

        subtitles = f"ass=filename={escape_filter_path(captions_path)}"
        fonts_dir = resource_path(self.settings.captions.fonts_dir)
        if fonts_dir.is_dir():
            subtitles += f":fontsdir={escape_filter_path(fonts_dir)}"
        filters.append(f"[base]{subtitles}[vout]")

        sfx_filters, sfx_label = self._sound_filters(effects, sound_files, n + 1 + (1 if has_music else 0))
        mix = ["[voice]"]
        ducking = has_music and cfg.ducking.enabled
        if ducking:
            filters.append(f"[0:a]volume={voice_volume},asplit=2[voice][voice_key]")
        else:
            filters.append(f"[0:a]volume={voice_volume}[voice]")
        if has_music:
            filters.append(f"[{n + 1}:a]volume={music_volume}[music_raw]")
            if ducking:
                # The voice drives the compressor: the music goes down while it speaks and comes back after.
                duck = cfg.ducking
                filters.append(
                    f"[music_raw][voice_key]sidechaincompress=threshold={duck.threshold}:ratio={duck.ratio}:"
                    f"attack=20:release={duck.release}:makeup=1[music]"
                )
            else:
                filters.append("[music_raw]anull[music]")
            mix.append("[music]")
        if sfx_label is not None:
            filters += sfx_filters
            mix.append(f"[{sfx_label}]")
        if len(mix) == 1:
            filters.append("[voice]anull[aout]")
        else:
            # normalize=0: otherwise amix divides every input by the number of inputs
            # and the voice ends up about twice as quiet. The voice is first: it sets the length.
            filters.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[aout]")

        return ";".join(filters)
