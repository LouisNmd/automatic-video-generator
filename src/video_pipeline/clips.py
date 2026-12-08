"""Animated clips: each key frame becomes the first frame of a short silent clip (MAGI-2, Sand AI).

Sand AI's Ark-compatible API is the only one of its interfaces that takes an
image as the *first frame* (``role: first_frame``); the native API only takes
reference images. The key frame is sent inline as a data URL, so nothing has
to be hosted.

Creating a task is billed and **not idempotent**: it is never resent
automatically after a timeout or a server error, only after a 429 (the
request was refused before any task was created). The task id is saved in
``clips/index.json`` as soon as it is known, so an interrupted run resumes
waiting for the same task instead of paying for a second one.

A clip is generated again only when its key frame, its motion prompt or the
model changes, or when it is too short for its scene even slowed down to
``clips.min_speed``. A clip dropped in ``clips/`` by hand is kept.
"""

from __future__ import annotations

import base64
import hashlib
import math
import mimetypes
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

import requests
from loguru import logger
from pydantic import BaseModel, Field
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from .config import Settings
from .utils import probe_duration
from .visuals import CREDITS, load_script
from .visuals.images import sha256
from .visuals.prompts import motion_prompt

INDEX = "index.json"
_VIDEO_SUFFIXES = (".mp4", ".mov", ".webm")
_RUNNING = ("queued", "running")
_FAILED = ("failed", "expired", "cancelled", "canceled")


class SandAPIError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{code or status} : {message}".strip())
        self.status = status
        self.code = code


class ClipStillRunning(RuntimeError):
    """The clip was not ready in time; its task keeps running and is picked up by the next run."""


def _rate_limited(error: BaseException) -> bool:
    return isinstance(error, SandAPIError) and error.status == 429


def _read_retryable(error: BaseException) -> bool:
    if isinstance(error, SandAPIError):
        return error.status == 429 or error.status >= 500
    return isinstance(error, requests.ConnectionError | requests.Timeout)


class SandClient:
    """Minimal client of Sand AI's Ark-compatible video generation API."""

    #: Seconds between two requests of the same kind: the API allows 20 creations and 20 reads a minute.
    min_gap = 60 / 18

    def __init__(self, settings: Settings, sleep: Callable[[float], None] = time.sleep) -> None:
        self.settings = settings
        self.sleep = sleep
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}

    @property
    def available(self) -> bool:
        return bool(self.settings.sand_api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.sand_api_key}", "Content-Type": "application/json"}

    def _throttle(self, kind: str) -> None:
        with self._lock:
            wait = self._last.get(kind, -math.inf) + self.min_gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self._last[kind] = time.monotonic()

    @staticmethod
    def _check(resp: requests.Response) -> dict[str, Any]:
        if resp.status_code >= 400:
            try:
                error = resp.json().get("error") or {}
            except ValueError:
                error = {}
            raise SandAPIError(resp.status_code, str(error.get("code", "")), str(error.get("message", resp.text[:300])))
        data: dict[str, Any] = resp.json()
        return data

    @staticmethod
    def data_url(path: Path) -> str:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"

    @retry(
        retry=retry_if_exception(_rate_limited),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=10, min=10, max=60),
        reraise=True,
    )
    def create(self, prompt: str, first_frame: Path, duration: int) -> str:
        """Start the generation of one clip and return its task id (billed once the task is accepted)."""
        cfg = self.settings.clips
        body: dict[str, Any] = {
            "model": cfg.model,
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "role": "first_frame", "image_url": {"url": self.data_url(first_frame)}},
            ],
            "duration": duration,
            "ratio": "9:16",
            "resolution": "1080p",
            "generate_audio": False,
        }
        if cfg.enhance_prompt is not None:
            body["enhance_prompt"] = cfg.enhance_prompt
        self._throttle("create")
        resp = requests.post(
            f"{cfg.base_url}/contents/generations/tasks", headers=self._headers, json=body, timeout=120
        )
        return str(self._check(resp)["id"])

    @retry(
        retry=retry_if_exception(_read_retryable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=10, min=10, max=60),
        reraise=True,
    )
    def get(self, task_id: str) -> dict[str, Any]:
        self._throttle("get")
        resp = requests.get(
            f"{self.settings.clips.base_url}/contents/generations/tasks/{task_id}", headers=self._headers, timeout=60
        )
        return self._check(resp)

    def wait(self, task_id: str) -> str:
        """Wait until the task succeeds and return the video URL (valid one hour).

        Raises:
            SandAPIError: if the task failed, expired or was cancelled.
            ClipStillRunning: if it is still running after ``clips.timeout_minutes``.
        """
        cfg = self.settings.clips
        deadline = time.monotonic() + cfg.timeout_minutes * 60
        while True:
            task = self.get(task_id)
            status = str(task.get("status", ""))
            if status == "succeeded":
                url = (task.get("content") or {}).get("video_url")
                if not url:
                    raise SandAPIError(200, "NoVideo", f"tâche {task_id} terminée sans vidéo")
                return str(url)
            if status in _FAILED:
                error = task.get("error") or {}
                raise SandAPIError(200, str(error.get("code", status)), str(error.get("message", status)))
            if time.monotonic() > deadline:
                raise ClipStillRunning(f"tâche {task_id} toujours en cours ({status})")
            self.sleep(cfg.poll_interval)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=20), reraise=True)
    def download(self, url: str, target: Path) -> Path:
        """Download the clip (the URL needs no API key)."""
        resp = requests.get(url, timeout=300)
        resp.raise_for_status()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(resp.content)
        return target


class ClipEntry(BaseModel):
    """The clip of one scene (``clips/index.json``)."""

    #: Model, prompt and key frame the clip was made from.
    key: str
    status: Literal["pending", "done", "manual"] = "pending"
    task_id: str = ""
    #: Duration asked to the model (whole seconds) and real duration of the file.
    requested: int = 0
    duration: float = 0.0
    file: str = ""
    sha256: str | None = None
    prompt: str = ""


class ClipsIndex(BaseModel):
    scenes: dict[str, ClipEntry] = Field(default_factory=dict)


def clip_length(scene_seconds: float, settings: Settings) -> int:
    """Whole seconds to ask for so the clip covers the scene, within the model's limits."""
    cfg = settings.clips
    return max(cfg.min_duration, min(cfg.max_duration, math.ceil(scene_seconds + cfg.margin)))


def clip_file(output_dir: Path, index: int) -> Path | None:
    for suffix in _VIDEO_SUFFIXES:
        path = output_dir / f"scene_{index:02d}{suffix}"
        if path.exists():
            return path
    return None


class ClipGenerator:
    """Animate every key frame into a clip at least as long as its scene."""

    def __init__(self, settings: Settings, client: SandClient | None = None) -> None:
        self.settings = settings
        self.client = client or SandClient(settings)
        self._index_lock = threading.Lock()

    def generate(
        self,
        raw_script: dict[str, Any],
        keyframes: list[Path],
        durations: list[float],
        output_dir: Path,
        force: set[int] | None = None,
        only: set[int] | None = None,
    ) -> list[Path | None]:
        """Make sure every scene has its clip, and return the clips in order.

        Args:
            raw_script: content of ``script.json``.
            keyframes: first frame of each scene (``visuals/scene_XX.png``).
            durations: how long each scene lasts in the voice-over, in seconds.
            output_dir: the run's ``clips`` folder.
            force: scene indexes whose clip must be generated again.
            only: when given, no other scene is generated or required (``regenerate clips --scene``);
                the clips of the other scenes are returned as they are, None when missing.

        Raises:
            ValueError: if SAND_API_KEY is missing while clips are needed.
            RuntimeError: if some clips are missing; the others are kept.
        """
        script = load_script(raw_script)
        if not len(script.scenes) == len(keyframes) == len(durations):
            raise ValueError(f"{len(script.scenes)} scènes, {len(keyframes)} images clés, {len(durations)} durées")
        force = force or set()
        output_dir.mkdir(parents=True, exist_ok=True)
        index = self.load_index(output_dir)
        min_speed = self.settings.clips.min_speed

        todo: dict[int, tuple[str, str, int]] = {}
        for i, (scene, frame, seconds) in enumerate(zip(script.scenes, keyframes, durations, strict=True)):
            if only is not None and i not in only:
                continue
            prompt = motion_prompt(script, scene)
            key = self._key(prompt, frame)
            entry = index.scenes.get(str(i))
            existing = clip_file(output_dir, i)
            if existing is not None and i not in force:
                digest = sha256(existing)
                # A pending entry still has the previous clip on disk: it is not a manual one.
                dropped = entry is None or (entry.status != "pending" and entry.sha256 != digest)
                if dropped or (entry is not None and entry.status == "manual"):
                    if dropped:
                        logger.info(f"{existing.name} : clip déposé à la main, conservé")
                    index.scenes[str(i)] = ClipEntry(
                        key=key, status="manual", file=existing.name, sha256=digest, duration=probe_duration(existing)
                    )
                    continue
                long_enough = entry is not None and entry.duration >= seconds * min_speed
                if entry is not None and entry.status == "done" and entry.key == key and long_enough:
                    continue
            todo[i] = (prompt, key, clip_length(seconds, self.settings))

        for name in [n for n in index.scenes if int(n) >= len(script.scenes)]:
            del index.scenes[name]
        self.save_index(output_dir, index)

        errors: dict[int, str] = {}
        if todo:
            if not self.client.available:
                raise ValueError(
                    "SAND_API_KEY manquant : ajoutez votre clé Sand AI dans .env, ou désactivez les clips "
                    "(clips.enabled: false) pour garder les images clés fixes"
                )
            seconds_asked = sum(length for _, _, length in todo.values())
            cost = seconds_asked * self.settings.clips.price_per_second
            logger.info(f"Clips : {len(todo)} à générer, {seconds_asked} s au total, ~{cost:.2f} $")
            errors = self._run(index, output_dir, keyframes, todo, force)

        self._write_credits(output_dir)
        required = range(len(script.scenes)) if only is None else sorted(only)
        missing = sorted(set(errors) | {i for i in required if clip_file(output_dir, i) is None})
        if missing:
            details = " ; ".join(f"scène {i} ({errors.get(i, 'aucun clip')})" for i in missing)
            raise RuntimeError(
                f"Clips manquants : {details}. Relancez la même commande : les clips encore en cours sont repris "
                "sans être payés deux fois. Pour un refus, modifiez le plan (shot) dans script.json."
            )
        logger.info(f"Clips : {len(todo)} générés, {len(script.scenes) - len(todo)} réutilisés")
        return [clip_file(output_dir, i) for i in range(len(script.scenes))]

    def _key(self, prompt: str, frame: Path) -> str:
        cfg = self.settings.clips
        parts = [cfg.model, str(cfg.enhance_prompt), prompt, sha256(frame)]
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]

    def _run(
        self,
        index: ClipsIndex,
        output_dir: Path,
        keyframes: list[Path],
        todo: dict[int, tuple[str, str, int]],
        force: set[int],
    ) -> dict[int, str]:
        def run(i: int) -> None:
            prompt, key, length = todo[i]
            entry = index.scenes.get(str(i))
            resumable = (
                entry is not None
                and entry.status == "pending"
                and entry.task_id
                and entry.key == key
                and entry.requested >= length
                and i not in force
            )
            if resumable:
                assert entry is not None
                logger.info(f"Scène {i} : reprise de la tâche {entry.task_id}")
                task_id = entry.task_id
            else:
                if entry is not None and entry.status == "pending" and entry.task_id:
                    logger.warning(f"Scène {i} : tâche {entry.task_id} abandonnée (plan modifié ou forcé)")
                task_id = self.client.create(prompt, keyframes[i], length)
                pending = ClipEntry(key=key, task_id=task_id, requested=length, prompt=prompt)
                self._save_entry(index, output_dir, i, pending)
                logger.info(f"Scène {i} : clip de {length} s demandé (tâche {task_id})")
            url = self.client.wait(task_id)
            target = output_dir / f"scene_{i:02d}.mp4"
            new = self.client.download(url, target.with_name(target.stem + ".new.mp4"))
            for suffix in _VIDEO_SUFFIXES:
                target.with_suffix(suffix).unlink(missing_ok=True)
            new.replace(target)
            done = ClipEntry(
                key=key,
                status="done",
                task_id=task_id,
                requested=length,
                duration=probe_duration(target),
                file=target.name,
                sha256=sha256(target),
                prompt=prompt,
            )
            self._save_entry(index, output_dir, i, done)
            logger.success(f"Scène {i} : clip prêt ({done.duration:.1f} s)")

        errors: dict[int, str] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(5, self.settings.clips.max_workers))) as pool:
            futures = {i: pool.submit(run, i) for i in sorted(todo)}
        for i, future in futures.items():
            try:
                future.result()
            except ClipStillRunning as e:
                logger.warning(f"Scène {i} : {e}")
                errors[i] = "toujours en cours, relancez plus tard"
            except Exception as e:
                logger.error(f"Scène {i} : clip en échec ({e})")
                errors[i] = str(e)
        return errors

    def _save_entry(self, index: ClipsIndex, output_dir: Path, i: int, entry: ClipEntry) -> None:
        with self._index_lock:
            index.scenes[str(i)] = entry
            self.save_index(output_dir, index)

    def _write_credits(self, output_dir: Path) -> None:
        """Add the clips to the disclosure used in the post caption."""
        path = output_dir.parent / CREDITS
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        line = f"Animations générées par IA ({self.settings.clips.model})"
        lines = [existing for existing in lines if not existing.startswith("Animations générées par IA")] + [line]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @staticmethod
    def load_index(output_dir: Path) -> ClipsIndex:
        path = output_dir / INDEX
        return ClipsIndex.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else ClipsIndex()

    @staticmethod
    def save_index(output_dir: Path, index: ClipsIndex) -> None:
        index.scenes = dict(sorted(index.scenes.items(), key=lambda kv: int(kv[0])))
        (output_dir / INDEX).write_text(index.model_dump_json(indent=2), encoding="utf-8")
