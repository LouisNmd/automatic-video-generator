"""Animated clips: each key frame becomes the first frame of a short silent clip (MAGI-2).

Two providers serve the same model at the same price (``clips.provider``):

- ``wavespeed`` (WaveSpeedAI, the default): the key frame is first uploaded to
  WaveSpeed's media storage (free, kept 7 days), then its URL is sent as the
  first frame.
- ``sandai`` (Sand AI, the model's maker): its Ark-compatible API is the only
  one of its interfaces that takes an image as the *first frame*
  (``role: first_frame``); the key frame is sent inline as a data URL. Sand AI
  did not sell credits yet in December 2026.

Creating a task is billed and **not idempotent**: it is never resent
automatically after a timeout or a server error, only after a 429 (the
request was refused before any task was created). The task id is saved in
``clips/index.json`` as soon as it is known, so an interrupted run resumes
waiting for the same task instead of paying for a second one. A task is only
resumed with the provider that created it.

A clip is generated again only when its key frame, its motion prompt or the
model changes, or when it is too short for its scene even slowed down to
``clips.min_speed``. Switching provider does not pay again for finished clips.
A clip dropped in ``clips/`` by hand is kept.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import math
import mimetypes
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

import requests
from loguru import logger
from pydantic import BaseModel, Field
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from . import costs, events
from .archive import records
from .clip_models import ClipModel, get_model
from .config import Settings
from .utils import probe_duration
from .visuals import CREDITS, load_script
from .visuals.images import sha256
from .visuals.prompts import motion_prompt

INDEX = "index.json"
_VIDEO_SUFFIXES = (".mp4", ".mov", ".webm")
PROVIDERS = ("wavespeed", "sandai")


class ClipAPIError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{code or status} : {message}".strip())
        self.status = status
        self.code = code


#: Former name, when Sand AI was the only provider.
SandAPIError = ClipAPIError


class ClipStillRunning(RuntimeError):
    """The clip was not ready in time; its task keeps running and is picked up by the next run."""


def _rate_limited(error: BaseException) -> bool:
    return isinstance(error, ClipAPIError) and error.status == 429


def _read_retryable(error: BaseException) -> bool:
    if isinstance(error, ClipAPIError):
        return error.status == 429 or error.status >= 500
    return isinstance(error, requests.ConnectionError | requests.Timeout)


class ClipClient:
    """What the clip generator needs from a provider: create a task, wait for it, download the video."""

    #: Value of ``clips.provider``, saved with each task so it is resumed with the same provider.
    name = ""
    #: Shown to the user when the key is missing.
    label = ""
    key_env = ""

    def __init__(
        self, settings: Settings, sleep: Callable[[float], None] = time.sleep, model: ClipModel | None = None
    ) -> None:
        self.settings = settings
        self.sleep = sleep
        #: The model this client makes clips with (the default one unless given).
        self.model: ClipModel = model or get_model(settings)
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        #: Seconds between two task creations, and between two status reads.
        self.min_gap = 60 / max(0.1, self._requests_per_minute())
        self.read_gap = self.min_gap

    def _requests_per_minute(self) -> float:
        raise NotImplementedError

    @property
    def api_key(self) -> str:
        raise NotImplementedError

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def key_parts(self) -> list[str]:
        """Provider settings that change the clip, for its cache key (the model is added by the generator)."""
        return []

    def _throttle(self, kind: str) -> None:
        gap = self.min_gap if kind == "create" else self.read_gap
        with self._lock:
            wait = self._last.get(kind, -math.inf) + gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self._last[kind] = time.monotonic()

    def create(self, prompt: str, first_frame: Path, duration: int) -> str:
        """Start the generation of one clip and return its task id (billed once the task is accepted)."""
        raise NotImplementedError

    def poll(self, task_id: str) -> tuple[str, str]:
        """Read a task once: ("done", video URL), ("failed", "code : message") or ("running", status)."""
        raise NotImplementedError

    def wait(self, task_id: str) -> str:
        """Wait until the task succeeds and return the video URL.

        Raises:
            ClipAPIError: if the task failed, expired or was cancelled.
            ClipStillRunning: if it is still running after ``clips.timeout_minutes``.
        """
        cfg = self.settings.clips
        deadline = time.monotonic() + cfg.timeout_minutes * 60
        while True:
            state, detail = self.poll(task_id)
            if state == "done":
                return detail
            if state == "failed":
                code, _, message = detail.partition(" : ")
                raise ClipAPIError(200, code, message or code)
            if time.monotonic() > deadline:
                raise ClipStillRunning(f"tâche {task_id} toujours en cours ({detail})")
            self.sleep(cfg.poll_interval)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=20), reraise=True)
    def download(self, url: str, target: Path) -> Path:
        """Download the clip (the URL needs no API key)."""
        resp = requests.get(url, timeout=300)
        resp.raise_for_status()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(resp.content)
        return target


class SandClient(ClipClient):
    """Minimal client of Sand AI's Ark-compatible video generation API."""

    name = "sandai"
    label = "Sand AI"
    key_env = "SAND_API_KEY"

    _FAILED = ("failed", "expired", "cancelled", "canceled")

    def _requests_per_minute(self) -> float:
        return self.settings.clips.sandai.requests_per_minute

    @property
    def api_key(self) -> str:
        return self.settings.sand_api_key

    def key_parts(self) -> list[str]:
        return [str(self.settings.clips.sandai.enhance_prompt)]

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    @staticmethod
    def _check(resp: requests.Response) -> dict[str, Any]:
        if resp.status_code >= 400:
            try:
                error = resp.json().get("error") or {}
            except ValueError:
                error = {}
            raise ClipAPIError(resp.status_code, str(error.get("code", "")), str(error.get("message", resp.text[:300])))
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
        cfg = self.settings.clips.sandai
        body: dict[str, Any] = {
            "model": self.settings.clips.model,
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
            f"{self.settings.clips.sandai.base_url}/contents/generations/tasks/{task_id}",
            headers=self._headers,
            timeout=60,
        )
        return self._check(resp)

    def poll(self, task_id: str) -> tuple[str, str]:
        task = self.get(task_id)
        status = str(task.get("status", ""))
        if status == "succeeded":
            url = (task.get("content") or {}).get("video_url")
            if not url:
                return "failed", f"NoVideo : tâche {task_id} terminée sans vidéo"
            return "done", str(url)
        if status in self._FAILED:
            error = task.get("error") or {}
            return "failed", f"{error.get('code', status)} : {error.get('message', status)}"
        return "running", status


class WaveSpeedClient(ClipClient):
    """Minimal client of WaveSpeedAI's API (``POST /<model>``, then ``GET /predictions/<id>/result``)."""

    name = "wavespeed"
    label = "WaveSpeedAI"
    key_env = "WAVESPEED_API_KEY"

    _FAILED = ("failed", "cancelled", "canceled", "timeout", "deleted")

    def __init__(
        self, settings: Settings, sleep: Callable[[float], None] = time.sleep, model: ClipModel | None = None
    ) -> None:
        super().__init__(settings, sleep, model)
        # Only creations count against the "predictions a minute" limit; reads are just spaced a little.
        self.read_gap = 1.0

    def _requests_per_minute(self) -> float:
        return self.settings.clips.wavespeed.requests_per_minute

    @property
    def api_key(self) -> str:
        return self.settings.wavespeed_api_key

    def key_parts(self) -> list[str]:
        # WaveSpeed never rewrites the prompt: same clip as Sand AI with enhance_prompt false,
        # so switching provider does not pay again for finished clips.
        return [str(False)]

    @property
    def _base(self) -> str:
        return self.settings.clips.wavespeed.base_url.rstrip("/")

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    @staticmethod
    def _check(resp: requests.Response) -> dict[str, Any]:
        """Return ``data`` from WaveSpeed's envelope ``{code, message, data}``."""
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        code = body.get("code")
        envelope_error = isinstance(code, int) and code >= 400
        if resp.status_code >= 400 or envelope_error:
            status = code if resp.status_code < 400 and isinstance(code, int) else resp.status_code
            message = str(body.get("message") or resp.text[:300])
            raise ClipAPIError(status, str(code or status), message)
        data = body.get("data")
        if not isinstance(data, dict):
            raise ClipAPIError(resp.status_code, "BadResponse", f"réponse inattendue : {resp.text[:300]}")
        return data

    @retry(
        retry=retry_if_exception(_read_retryable),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=5, min=5, max=60),
        reraise=True,
    )
    def upload(self, path: Path) -> str:
        """Upload the key frame (free, kept 7 days by WaveSpeed) and return the URL to send to the model.

        Two steps: ask for an upload ticket with the exact size, then PUT the bytes to the signed URL with
        the headers of the ticket (and no API key).
        """
        content = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        resp = requests.post(
            f"{self._base}/media/uploads",
            headers=self._headers,
            json={"filename": path.name, "size": len(content), "content_type": mime},
            timeout=60,
        )
        ticket = self._check(resp)
        upload = ticket.get("upload") or {}
        url, download_url = upload.get("url"), ticket.get("download_url")
        if not url or not download_url:
            raise ClipAPIError(resp.status_code, "BadResponse", f"ticket d'envoi incomplet : {resp.text[:300]}")
        method = str(upload.get("method") or "PUT").upper()
        headers = {str(k): str(v) for k, v in (upload.get("headers") or {}).items()}
        headers.setdefault("Content-Type", mime)
        put = requests.request(method, str(url), headers=headers, data=content, timeout=120)
        if put.status_code >= 300:
            raise ClipAPIError(put.status_code, "UploadFailed", f"envoi de {path.name} refusé : {put.text[:300]}")
        return str(download_url)

    def create(self, prompt: str, first_frame: Path, duration: int) -> str:
        image_url = self.upload(first_frame)
        return self._submit(prompt, image_url, duration)

    @retry(
        retry=retry_if_exception(_rate_limited),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=10, min=10, max=60),
        reraise=True,
    )
    def _submit(self, prompt: str, image_url: str, duration: int) -> str:
        body: dict[str, Any] = {"image": image_url, "prompt": prompt, "duration": duration, **self.model.options}
        self._throttle("create")
        resp = requests.post(
            f"{self._base}/{self.model.path.strip('/')}",
            headers=self._headers,
            json=body,
            timeout=120,
        )
        task_id = self._check(resp).get("id")
        if not task_id:
            raise ClipAPIError(resp.status_code, "BadResponse", f"pas d'identifiant de tâche : {resp.text[:300]}")
        return str(task_id)

    @retry(
        retry=retry_if_exception(_read_retryable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=10, min=10, max=60),
        reraise=True,
    )
    def get(self, task_id: str) -> dict[str, Any]:
        self._throttle("get")
        resp = requests.get(f"{self._base}/predictions/{task_id}/result", headers=self._headers, timeout=60)
        return self._check(resp)

    def poll(self, task_id: str) -> tuple[str, str]:
        task = self.get(task_id)
        status = str(task.get("status", ""))
        if status == "completed":
            outputs = task.get("outputs") or []
            first = outputs[0] if outputs else None
            url = first.get("url") if isinstance(first, dict) else first
            if not url:
                return "failed", f"NoVideo : tâche {task_id} terminée sans vidéo"
            return "done", str(url)
        if status in self._FAILED:
            error = task.get("error")
            if isinstance(error, dict):
                return "failed", f"{error.get('code', status)} : {error.get('message', status)}"
            return "failed", f"{task.get('code') or status} : {error or status}"
        return "running", status


def make_client(settings: Settings, model: ClipModel | None = None) -> ClipClient:
    """The client of ``model``'s provider (of ``clips.provider`` for the default model)."""
    provider = (model.provider if model is not None else settings.clips.provider).strip().lower()
    if provider == "wavespeed":
        return WaveSpeedClient(settings, model=model)
    if provider == "sandai":
        return SandClient(settings, model=model)
    raise ValueError(
        f"clips.provider inconnu : {settings.clips.provider!r} (valeurs possibles : {', '.join(PROVIDERS)})"
    )


class ClipEntry(BaseModel):
    """The clip of one scene (``clips/index.json``)."""

    #: Model, prompt and key frame the clip was made from.
    key: str
    status: Literal["pending", "done", "manual"] = "pending"
    task_id: str = ""
    #: Provider of the task (``clips.provider``); before WaveSpeed, every task was Sand AI's.
    provider: str = "sandai"
    #: Duration asked to the model (whole seconds) and real duration of the file.
    requested: int = 0
    duration: float = 0.0
    file: str = ""
    sha256: str | None = None
    prompt: str = ""
    #: Model that made the clip (``clip_models``); "" for clips made before the catalogue (the default model).
    model: str = ""
    #: Hash of the motion prompt and the key frame only: the same clip whatever the model, so a clip made
    #: with another model is kept (""  for clips made before this field).
    base: str = ""


class ClipsIndex(BaseModel):
    scenes: dict[str, ClipEntry] = Field(default_factory=dict)
    #: Scenes animated by ``animate`` / ``assemble``; None = every scene. The other scenes stay stills in the
    #: video, and their clips (paid or made by hand) are kept on disk, never deleted.
    selected: list[int] | None = None
    #: Model of a scene (scene index → catalogue id) and seconds asked for it (#161). Absent = the model of the
    #: launch (``clips.model`` or ``--model``) and ``clip_length()``; never written to ``clips.model``.
    scene_models: dict[str, str] = Field(default_factory=dict)
    scene_durations: dict[str, int] = Field(default_factory=dict)


def clip_length(scene_seconds: float, settings: Settings, model: ClipModel | None = None) -> int:
    """Whole seconds to ask for so the clip covers the scene, within the model's limits."""
    model = model or get_model(settings)
    return max(model.min_duration, min(model.max_duration, math.ceil(scene_seconds + settings.clips.margin)))


def clip_file(output_dir: Path, index: int) -> Path | None:
    for suffix in _VIDEO_SUFFIXES:
        path = output_dir / f"scene_{index:02d}{suffix}"
        if path.exists():
            return path
    return None


def _same_clip(entry: ClipEntry, key: str, base: str) -> bool:
    """Made from the same prompt and key frame (whatever the model), or with exactly these settings."""
    return entry.key == key or (entry.base != "" and entry.base == base)


class ClipGenerator:
    """Animate every key frame into a clip at least as long as its scene."""

    def __init__(self, settings: Settings, client: ClipClient | None = None) -> None:
        self.settings = settings
        self._client = client
        #: One client per provider, built on first use: the clients of a provider share its rate limits.
        self._providers: dict[str, ClipClient] = {}
        self._index_lock = threading.Lock()

    @property
    def client(self) -> ClipClient:
        """The client of the default model (``clips.model``)."""
        return self.client_for(get_model(self.settings))

    @client.setter
    def client(self, client: ClipClient) -> None:
        self._client = client

    def client_for(self, model: ClipModel) -> ClipClient:
        """A client that makes ``model``'s clips, built on first use (a wrong setting matters only then)."""
        if self._client is not None:
            return self._client
        base = self._providers.get(model.provider)
        if base is None:
            base = make_client(self.settings, model)
            self._providers[model.provider] = base
        # A copy shares the rate limits and the lock of its provider, and carries its own model.
        clone = copy.copy(base)
        clone.model = model
        return clone

    def generate(
        self,
        raw_script: dict[str, Any],
        keyframes: list[Path | None],
        durations: list[float],
        output_dir: Path,
        force: set[int] | None = None,
        only: set[int] | None = None,
        model: ClipModel | None = None,
    ) -> list[Path | None]:
        """Make sure every selected scene has its clip, and return the clips in order.

        Args:
            raw_script: content of ``script.json``.
            keyframes: first frame of each scene (``visuals/scene_XX.png``).
            durations: how long each scene lasts in the voice-over, in seconds.
            output_dir: the run's ``clips`` folder.
            force: scene indexes whose clip must be generated again.
            only: when given, no other scene is generated or required (``regenerate clips --scene``);
                the clips of the other scenes are returned as they are, None when missing.
            model: the model making the missing clips (the default one when None). A clip made with
                another model is kept, not made again, unless its scene is in ``force``.

        Raises:
            ValueError: if the provider's API key is missing while clips are needed.
            RuntimeError: if some clips are missing; the others are kept.
        """
        script = load_script(raw_script)
        if not len(script.scenes) == len(keyframes) == len(durations):
            raise ValueError(f"{len(script.scenes)} scènes, {len(keyframes)} images clés, {len(durations)} durées")
        force = force or set()
        model = model or get_model(self.settings)
        output_dir.mkdir(parents=True, exist_ok=True)
        index = self.load_index(output_dir)
        chosen = self._chosen(index, len(script.scenes), output_dir)
        min_speed = self.settings.clips.min_speed

        todo: dict[int, tuple[str, str, int, str, ClipModel]] = {}
        blocked: dict[int, str] = {}
        for i, (scene, frame, seconds) in enumerate(zip(script.scenes, keyframes, durations, strict=True)):
            if only is not None and i not in only:
                continue
            if i not in chosen:
                continue
            if frame is None:
                # A 2D scene has no key frame (#271): a clip starts from one, so it is drawn first, on request.
                blocked[i] = "pas d'image clé : dessinez-la d'abord (« Dessiner l'image clé »)"
                continue
            prompt = motion_prompt(script, scene, self.settings.clips.motion_style)
            model_i = self.model_for(index, i, model)
            client = self.client_for(model_i)
            key = self._key(prompt, frame, model_i, client)
            base = self._base(prompt, frame)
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
                    events.scene("clips", i, "reused", detail="déposé à la main")
                    continue
                # A duration chosen for the scene is the user's: a clip already made keeps being used, and only
                # « regenerate » (force) applies a new choice. Otherwise the clip must cover the scene.
                chosen_length = str(i) in index.scene_durations
                long_enough = chosen_length or (entry is not None and entry.duration >= seconds * min_speed)
                if entry is not None and entry.status == "done" and _same_clip(entry, key, base) and long_enough:
                    events.scene("clips", i, "reused")
                    continue
            if entry is not None and entry.status == "pending" and entry.task_id and i not in force:
                pending_model = entry.model or self.settings.clips.model
                if entry.base == base and pending_model != model_i.id:
                    # Paid and still running with another model: waiting for it is free, a new task would pay again.
                    blocked[i] = (
                        f"tâche encore en cours avec {pending_model} : relancez plus tard, "
                        f"ou demandez {pending_model} (--model {pending_model})"
                    )
                    continue
            todo[i] = (prompt, key, self.length_for(index, i, seconds, model_i), base, model_i)

        for name in [n for n in index.scenes if int(n) >= len(script.scenes)]:
            del index.scenes[name]
        self.save_index(output_dir, index)

        errors: dict[int, str] = dict(blocked)
        if todo:
            for model_i in {entry[4].id: entry[4] for entry in todo.values()}.values():
                client = self.client_for(model_i)
                if not client.available:
                    raise ValueError(
                        f"{client.key_env} manquant : ajoutez votre clé {client.label} dans .env "
                        f"(clips.provider: {client.name}), ou désactivez les clips (clips.enabled: false) "
                        "pour garder les images clés fixes"
                    )
            seconds_asked = sum(entry[2] for entry in todo.values())
            cost = sum(entry[2] * entry[4].price_per_second for entry in todo.values())
            labels = ", ".join(sorted({entry[4].label for entry in todo.values()}))
            logger.info(f"Clips ({labels}) : {len(todo)} à générer, {seconds_asked} s au total, ~{cost:.2f} $")
            errors.update(self._run(index, output_dir, keyframes, todo, force))

        required = [i for i in range(len(script.scenes)) if (only is None or i in only) and i in chosen]
        missing = sorted(set(errors) | {i for i in required if clip_file(output_dir, i) is None})
        if missing:
            details = " ; ".join(f"scène {i + 1} ({errors.get(i, 'aucun clip')})" for i in missing)
            raise RuntimeError(
                f"Clips manquants : {details}. Relancez la même commande : les clips encore en cours sont repris "
                "sans être payés deux fois. Pour un refus, modifiez le plan (shot) dans script.json."
            )
        logger.info(f"Clips : {len(todo)} générés, {len(script.scenes) - len(todo)} réutilisés")
        clips = [clip_file(output_dir, i) if i in chosen else None for i in range(len(script.scenes))]
        self._write_credits(output_dir, self._used_models(index, clips))
        return clips

    def plan(
        self,
        raw_script: dict[str, Any],
        keyframes: list[Path | None],
        durations: list[float],
        output_dir: Path,
        force: set[int] | None = None,
        only: set[int] | None = None,
        redrawn: set[int] | None = None,
        model: ClipModel | None = None,
    ) -> dict[int, int]:
        """Seconds that :meth:`generate` would ask for, by scene, without creating anything.

        ``redrawn``: scenes whose key frame will be drawn again first (their clip is then needed too).
        A clip still pending at the provider is not counted: resuming it is free.
        """
        script = load_script(raw_script)
        force, redrawn = force or set(), redrawn or set()
        model = model or get_model(self.settings)
        index = self.load_index(output_dir)
        chosen = self._chosen(index, len(script.scenes), output_dir)
        min_speed = self.settings.clips.min_speed
        todo: dict[int, int] = {}
        for i, scene in enumerate(script.scenes):
            if only is not None and i not in only:
                continue
            if i not in chosen:
                continue
            model_i = self.model_for(index, i, model)
            client = self.client_for(model_i)
            seconds = durations[i] if i < len(durations) else float(model_i.min_duration)
            length = self.length_for(index, i, seconds, model_i)
            frame = keyframes[i] if i < len(keyframes) else None
            entry = index.scenes.get(str(i))
            if frame is None or i in redrawn or i in force:
                todo[i] = length
                continue
            prompt = motion_prompt(script, scene, self.settings.clips.motion_style)
            key = self._key(prompt, frame, model_i, client)
            base = self._base(prompt, frame)
            existing = clip_file(output_dir, i)
            if existing is not None:
                digest = sha256(existing)
                dropped = entry is None or (entry.status != "pending" and entry.sha256 != digest)
                if dropped or (entry is not None and entry.status == "manual"):
                    continue
                long_enough = str(i) in index.scene_durations or (
                    entry is not None and entry.duration >= seconds * min_speed
                )
                if entry is not None and entry.status == "done" and _same_clip(entry, key, base) and long_enough:
                    continue
            if (
                entry is not None
                and entry.status == "pending"
                and entry.task_id
                and entry.base == base
                and (entry.model or self.settings.clips.model) != model_i.id
            ):
                continue  # blocked by generate(): nothing is paid for it here either
            pending = entry is not None and entry.status == "pending" and entry.key == key and entry.requested >= length
            if pending and entry is not None and entry.provider == client.name:
                continue
            todo[i] = length
        return todo

    def model_for(self, index: ClipsIndex, i: int, default: ClipModel) -> ClipModel:
        """The model of scene ``i``: the one chosen for it (#161), else ``default`` (the model of the launch).

        Raises:
            ValueError: for a model that is not in the catalogue any more.
        """
        name = index.scene_models.get(str(i))
        return get_model(self.settings, name) if name else default

    def length_for(self, index: ClipsIndex, i: int, scene_seconds: float, model: ClipModel) -> int:
        """Whole seconds asked for scene ``i``: the duration chosen for it within the model's limits, else
        :func:`clip_length`."""
        chosen = index.scene_durations.get(str(i))
        if chosen is None:
            return clip_length(scene_seconds, self.settings, model)
        return max(model.min_duration, min(model.max_duration, chosen))

    def _key(self, prompt: str, frame: Path, model: ClipModel, client: ClipClient) -> str:
        parts = [model.id, *client.key_parts(), prompt, sha256(frame)]
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _base(prompt: str, frame: Path) -> str:
        """What a clip is made from, whatever the model: the motion prompt and the key frame."""
        return hashlib.sha256("\n".join([prompt, sha256(frame)]).encode("utf-8")).hexdigest()[:16]

    def _used_models(self, index: ClipsIndex, clips: list[Path | None]) -> list[str]:
        """Model of each clip the video uses, once each (clips without a model entry are the default model)."""
        used: list[str] = []
        for i, clip in enumerate(clips):
            if clip is None:
                continue
            entry = index.scenes.get(str(i))
            name = entry.model if entry is not None and entry.model else self.settings.clips.model
            if name not in used:
                used.append(name)
        return used

    def _run(
        self,
        index: ClipsIndex,
        output_dir: Path,
        keyframes: list[Path | None],
        todo: dict[int, tuple[str, str, int, str, ClipModel]],
        force: set[int],
    ) -> dict[int, str]:
        def run(i: int) -> None:
            prompt, key, length, base, model = todo[i]
            client = self.client_for(model)
            entry = index.scenes.get(str(i))
            resumable = (
                entry is not None
                and entry.status == "pending"
                and entry.task_id
                and entry.key == key
                and entry.requested >= length
                and entry.provider == client.name
                and i not in force
            )
            if resumable:
                assert entry is not None
                logger.info(f"Scène {i} : reprise de la tâche {entry.task_id}")
                task_id = entry.task_id
                events.scene("clips", i, "resumed", task_id=task_id)
            else:
                if entry is not None and entry.status == "pending" and entry.task_id:
                    reason = (
                        f"lancée chez {entry.provider}, fournisseur changé"
                        if entry.provider != client.name
                        else "plan modifié ou forcé"
                    )
                    logger.warning(f"Scène {i} : tâche {entry.task_id} abandonnée ({reason})")
                frame = keyframes[i]
                assert frame is not None  # a scene without key frame is blocked before it reaches here
                task_id = client.create(prompt, frame, length)
                costs.record_clip(
                    self.settings,
                    client.name,
                    task_id,
                    length,
                    i,
                    output_dir.parent,
                    model_id=model.id,
                    price=model.price_per_second,
                )
                pending = ClipEntry(
                    key=key,
                    task_id=task_id,
                    provider=client.name,
                    requested=length,
                    prompt=prompt,
                    model=model.id,
                    base=base,
                )
                self._save_entry(index, output_dir, i, pending)
                logger.info(f"Scène {i} : clip de {length} s demandé (tâche {task_id})")
                events.scene("clips", i, "created", task_id=task_id, seconds=length)
            events.scene("clips", i, "pending", task_id=task_id)
            url = client.wait(task_id)
            target = output_dir / f"scene_{i:02d}.mp4"
            new = client.download(url, target.with_name(target.stem + ".new.mp4"))
            for suffix in _VIDEO_SUFFIXES:
                target.with_suffix(suffix).unlink(missing_ok=True)
            new.replace(target)
            done = ClipEntry(
                key=key,
                status="done",
                task_id=task_id,
                provider=client.name,
                requested=length,
                duration=probe_duration(target),
                file=target.name,
                sha256=sha256(target),
                prompt=prompt,
                model=model.id,
                base=base,
            )
            self._save_entry(index, output_dir, i, done)
            logger.success(f"Scène {i} : clip prêt ({done.duration:.1f} s)")
            events.scene("clips", i, "done", task_id=task_id, detail=f"{done.duration:.1f} s")

        errors: dict[int, str] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(5, self.settings.clips.max_workers))) as pool:
            futures = {i: pool.submit(run, i) for i in sorted(todo)}
        for i, future in futures.items():
            try:
                future.result()
            except ClipStillRunning as e:
                logger.warning(f"Scène {i} : {e}")
                errors[i] = "toujours en cours, relancez plus tard"
                events.scene("clips", i, "pending", detail=errors[i])
            except Exception as e:
                logger.error(f"Scène {i} : clip en échec ({e})")
                errors[i] = str(e)
                events.scene("clips", i, "failed", error=str(e))
        return errors

    def _save_entry(self, index: ClipsIndex, output_dir: Path, i: int, entry: ClipEntry) -> None:
        with self._index_lock:
            index.scenes[str(i)] = entry
            self.save_index(output_dir, index)

    def _write_credits(self, output_dir: Path, models: list[str]) -> None:
        """Disclose the animations in the post caption, only while the video actually uses one."""
        path = output_dir.parent / CREDITS
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines = [existing for existing in lines if not existing.startswith("Animations générées par IA")]
        if models:
            lines.append(f"Animations générées par IA ({', '.join(models)})")
        if lines or path.exists():
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @staticmethod
    def _chosen(index: ClipsIndex, count: int, output_dir: Path) -> set[int]:
        """The scenes that may be animated: the selection of the run, all scenes when there is none."""
        chosen = set(range(count)) if index.selected is None else set(index.selected)
        return chosen - set(records.active(output_dir.parent))  # an archive picture is never animated (#305)

    @staticmethod
    def selection(output_dir: Path) -> list[int] | None:
        """Scenes selected for animation (None = all of them)."""
        return ClipGenerator.load_index(output_dir).selected

    @staticmethod
    def set_selection(output_dir: Path, scenes: Iterable[int] | None, count: int) -> None:
        """Store which scenes are animated. Clips of the other scenes are kept, never deleted.

        Raises:
            ValueError: for a scene index outside the script.
        """
        if scenes is not None:
            scenes = sorted(set(scenes))
            outside = [i for i in scenes if not 0 <= i < count]
            if outside:
                raise ValueError(f"Scène(s) inconnue(s) : {', '.join(map(str, outside))} (le script en a {count})")
        output_dir.mkdir(parents=True, exist_ok=True)
        index = ClipGenerator.load_index(output_dir)
        index.selected = None if scenes is None else list(scenes)
        ClipGenerator.save_index(output_dir, index)

    @staticmethod
    def add_to_selection(output_dir: Path, scenes: Iterable[int], count: int) -> None:
        """Add scenes to the selection, when there is one (``regenerate clips --scene``)."""
        current = ClipGenerator.selection(output_dir)
        if current is not None:
            ClipGenerator.set_selection(output_dir, [*current, *scenes], count)

    @staticmethod
    def load_index(output_dir: Path) -> ClipsIndex:
        path = output_dir / INDEX
        return ClipsIndex.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else ClipsIndex()

    @staticmethod
    def save_index(output_dir: Path, index: ClipsIndex) -> None:
        index.scenes = dict(sorted(index.scenes.items(), key=lambda kv: int(kv[0])))
        (output_dir / INDEX).write_text(index.model_dump_json(indent=2), encoding="utf-8")
