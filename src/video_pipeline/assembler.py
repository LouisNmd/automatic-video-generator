"""Video assembler using FFmpeg."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from loguru import logger

from .camera import CameraPlan, plan_camera, x_expression, y_expression, zoom_expression
from .config import Settings, resource_path
from .effects import Effects, SceneEffects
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
        music_start: float = 0.0,
        music_gain_db: float = 0.0,
    ) -> Path:
        """Build the final MP4.

        Args:
            visuals: one image per scene, in order (shown when the scene has no clip).
            durations: how long each image stays on screen, in seconds.
            voice_path: voice-over audio.
            captions_path: ASS subtitles burnt into the video.
            output_path: where to write the MP4.
            music_path: optional background music (looped if too short), starting at ``music_start`` seconds.
            music_gain_db: fixed gain applied to the music before its volume and the ducking (the user's own music,
                brought to the level of the shipped tracks, #150); 0 = none.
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
            sources,
            durations,
            voice_path,
            captions_path,
            output_path,
            music_path,
            clip_durations,
            effects,
            music_start,
            music_gain_db,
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
        music_start: float = 0.0,
        music_gain_db: float = 0.0,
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
            cmd += ["-stream_loop", "-1"]
            if music_start > 0:
                cmd += ["-ss", f"{music_start:.3f}"]
            cmd += ["-i", str(music_path)]
        sound_files = self._sound_files(effects)
        for path in sound_files.values():
            cmd += ["-i", str(path)]

        cmd += [
            "-filter_complex",
            self._build_filter_complex(
                durations, captions_path, has_music, clip_durations, effects, sound_files, music_gain_db
            ),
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

    # ------------------------------------------------------------ from segments (#163)

    def captions_filter(self, captions_path: Path) -> str:
        """The ``ass`` filter that burns the captions (same fonts folder as the one-pass assembly)."""
        subtitles = f"ass=filename={escape_filter_path(captions_path)}"
        fonts_dir = resource_path(self.settings.captions.fonts_dir)
        if fonts_dir.is_dir():
            subtitles += f":fontsdir={escape_filter_path(fonts_dir)}"
        return subtitles

    def build_captioned_command(self, concat_list: Path, captions_path: Path, output_path: Path) -> list[str]:
        """Join the segments (encoded, no audio) and burn the captions: the video, encoded once at final quality."""
        fps = self.settings.assembler.fps
        return [
            ffmpeg(),
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-vf",
            self.captions_filter(captions_path),
            "-an",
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
            str(output_path),
        ]

    def build_mux_command(
        self,
        video_path: Path,
        voice_path: Path,
        output_path: Path,
        total: float,
        music_path: Path | None = None,
        effects: Effects | None = None,
        music_start: float = 0.0,
        music_gain_db: float = 0.0,
    ) -> list[str]:
        """Mix the whole audio in one pass (voice, music with ducking, sounds) under the finished video, copied."""
        has_music = music_path is not None and music_path.exists()
        cmd = [ffmpeg(), "-v", "error", "-y", "-i", str(video_path), "-i", str(voice_path)]
        if has_music:
            cmd += ["-stream_loop", "-1"]
            if music_start > 0:
                cmd += ["-ss", f"{music_start:.3f}"]
            cmd += ["-i", str(music_path)]
        sound_files = self._sound_files(effects)
        for path in sound_files.values():
            cmd += ["-i", str(path)]
        filters = self._audio_filters(
            total,
            has_music,
            effects,
            sound_files,
            music_gain_db,
            voice_input=1,
            music_input=2,
            first_sound_input=2 + (1 if has_music else 0),
        )
        cmd += [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-t",
            f"{total:.3f}",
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

    def _camera(self, index: int, duration: float, fx: SceneEffects | None, ken_burns: bool) -> CameraPlan:
        """The zoom of one scene (see ``camera.py``): one way only, at a bounded speed."""
        cfg = self.settings.assembler
        moves = cfg.ken_burns_moves or ["in"]
        move: str | None = moves[index % len(moves)] if ken_burns else None
        if ken_burns and fx is not None and fx.camera_move is not None:
            move = None if fx.camera_move == "none" else fx.camera_move  # the move chosen for this scene (#161)
        frames = max(1, round(duration * cfg.fps))
        return plan_camera(self.settings, index, frames, move, fx.impact_frame if fx is not None else None)

    def _flash(self, fx: SceneEffects | None) -> str:
        """White frames fading out at the start of the scene (inside it: its length never changes)."""
        if fx is None or not fx.flash or self.settings.assembler.flash.frames <= 0:
            return ""
        return f",fade=type=in:start_frame=0:nb_frames={self.settings.assembler.flash.frames}:color=white"

    def _zoompan(self, plan: CameraPlan) -> str:
        cfg = self.settings.assembler
        width, height = cfg.size
        z, x, y = zoom_expression(plan), x_expression(plan), y_expression()
        return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={width}x{height}:fps={cfg.fps}"

    def _static_zoom(self, plan: CameraPlan) -> str:
        """A fixed tighter framing (the punch-in alone): a plain crop, nothing moves so nothing can shake."""
        if plan.punch <= 0:
            return ""
        width, height = self.settings.assembler.size
        z = plan.static_zoom
        return f",crop=w=iw/{z:.5f}:h=ih/{z:.5f}:x=(iw-ow)/2:y=(ih-oh)/2,scale={width}:{height}:flags=lanczos,setsar=1"

    def _scene_filter(self, index: int, duration: float, fx: SceneEffects | None = None) -> str:
        """Video filter chain for one still image."""
        cfg = self.settings.assembler
        width, height = cfg.size
        plan = self._camera(index, duration, fx, cfg.ken_burns)
        if not plan.moves:
            fitted = (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,fps={cfg.fps}"
            )
            return f"{fitted}{self._static_zoom(plan)}{self._flash(fx)},format=yuv420p"
        # zoompan rounds positions to whole pixels: it works on a 2x canvas so the motion stays smooth.
        canvas = (
            f"scale={2 * width}:{2 * height}:force_original_aspect_ratio=increase,"
            f"crop={2 * width}:{2 * height},setsar=1"
        )
        return f"{canvas},{self._zoompan(plan)},setsar=1{self._flash(fx)},format=yuv420p"

    def _clip_filter(
        self, duration: float, clip_duration: float, index: int = 0, fx: SceneEffects | None = None
    ) -> str:
        """Video filter chain for one clip: fill the screen, fit the scene's duration.

        A clip longer than its scene is cut; a shorter one is slowed down (to ``clips.min_speed`` at most), then
        its last frame is held. The cut's framing and the key-word push are applied after this fitting; a clip gets
        no Ken Burns. The push is drawn on a 2x canvas (no shaking); the framing alone is a plain crop.
        """
        cfg = self.settings.assembler
        width, height = cfg.size
        stretch = min(max(1.0, duration / max(clip_duration, 0.01)), 1 / self.settings.clips.min_speed)
        plan = self._camera(index, duration, fx, ken_burns=False)
        motion = ""
        if plan.moves:
            motion = f",scale={2 * width}:{2 * height}:flags=bicubic,{self._zoompan(plan)},setsar=1"
        else:
            motion = self._static_zoom(plan)
        return (
            f"setpts={stretch:.4f}*(PTS-STARTPTS),"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,"
            f"fps={cfg.fps},tpad=stop_mode=clone:stop_duration={duration:.3f},"
            f"trim=duration={duration:.3f},setpts=PTS-STARTPTS{motion}{self._flash(fx)},format=yuv420p"
        )

    # ------------------------------------------------------------------ sound

    @staticmethod
    def _sound_files(effects: Effects | None) -> dict[str, Path]:
        """The distinct sound files used by the sounds of ``effects`` (in order of first use)."""
        files: dict[str, Path] = {}
        for sound in effects.sounds if effects is not None else []:
            if sound.file is not None:
                files.setdefault(str(sound.file), sound.file)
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
        for offset, key in enumerate(sound_files):
            sounds = [sound for sound in effects.sounds if sound.file is not None and str(sound.file) == key]
            source = f"{first_input + offset}:a"
            labels = [f"f{offset}s{n}" for n in range(len(sounds))]
            if len(sounds) == 1:
                filters.append(f"[{source}]anull[{labels[0]}_raw]")
            else:
                outputs = "".join(f"[{label}_raw]" for label in labels)
                filters.append(f"[{source}]asplit={len(sounds)}{outputs}")
            for label, sound in zip(labels, sounds, strict=True):
                # A shortened riser keeps the part of it that ends on its peak, which must still land on the cut.
                cut = f"atrim=start={sound.skip:.3f},asetpts=PTS-STARTPTS," if sound.skip > 0.0005 else ""
                delay = round(max(0.0, sound.start) * 1000)
                filters.append(f"[{label}_raw]{cut}adelay={delay}:all=1,volume={volumes[sound.kind]}[{label}]")
                placed.append(f"[{label}]")
        if len(placed) == 1:
            filters.append(f"{placed[0]}anull[sfx]")
        else:
            filters.append(f"{''.join(placed)}amix=inputs={len(placed)}:duration=longest:normalize=0[sfx]")
        return filters, "sfx"

    def _audio_filters(
        self,
        total: float,
        has_music: bool,
        effects: Effects | None,
        sound_files: dict[str, Path],
        music_gain_db: float,
        voice_input: int,
        music_input: int,
        first_sound_input: int,
    ) -> list[str]:
        """The audio graph, ending on ``[aout]``: voice, music (gain, fades, ducking) and sounds, mixed in one pass.

        Shared by the one-pass assembly and the assembly from segments (#163): the inputs are told by index.
        """
        cfg = self.settings.assembler
        voice_volume = cfg.voice_volume
        music_volume = cfg.music_volume
        filters: list[str] = []
        sfx_filters, sfx_label = self._sound_filters(effects, sound_files, first_sound_input)
        mix = ["[voice]"]
        ducking = has_music and cfg.ducking.enabled
        if ducking:
            filters.append(f"[{voice_input}:a]volume={voice_volume},asplit=2[voice][voice_key]")
        else:
            filters.append(f"[{voice_input}:a]volume={voice_volume}[voice]")
        if has_music:
            # A short fade-in, and a fade-out over the last seconds so the music does not stop dead.
            fade_in, fade_out = cfg.music_fade_in, min(cfg.music_fade_out, total)
            fades = ""
            if fade_in > 0:
                fades += f",afade=t=in:st=0:d={fade_in:g}"
            if fade_out > 0:
                fades += f",afade=t=out:st={max(0.0, total - fade_out):.3f}:d={fade_out:g}"
            # The fixed gain of a user's own track comes first: the volume and the ducking work on the corrected level.
            gain = f"volume={music_gain_db:g}dB," if music_gain_db else ""
            filters.append(f"[{music_input}:a]{gain}volume={music_volume}{fades}[music_raw]")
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

        return filters

    def _build_filter_complex(
        self,
        durations: list[float],
        captions_path: Path,
        has_music: bool,
        clip_durations: list[float | None] | None = None,
        effects: Effects | None = None,
        sound_files: dict[str, Path] | None = None,
        music_gain_db: float = 0.0,
    ) -> str:
        n = len(durations)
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

        filters.append(f"[base]{self.captions_filter(captions_path)}[vout]")

        filters += self._audio_filters(
            sum(durations),
            has_music,
            effects,
            sound_files,
            music_gain_db,
            voice_input=0,
            music_input=n + 1,
            first_sound_input=n + 1 + (1 if has_music else 0),
        )

        return ";".join(filters)
