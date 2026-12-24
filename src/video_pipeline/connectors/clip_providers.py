"""The animation providers: create a task, wait for it, download the video.

Creating a task is billed and **not idempotent**: it is never resent automatically after a timeout or a server
error, only after a 429 (the request was refused before any task was created). Reads and downloads are free and
retried.
"""

from __future__ import annotations

import math
import mimetypes
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from ..core.clip_models import ClipModel, get_model
from ..core.config import Settings


class ClipAPIError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{code or status} : {message}".strip())
        self.status = status
        self.code = code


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

    #: Saved with each task so it is resumed with the same provider.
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
        # Kept in the key: the clips already made, here or by Sand AI without prompt rewriting, stay up to date.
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
    """The client of ``model``'s provider."""
    provider = model.provider if model is not None else "wavespeed"
    if provider == "wavespeed":
        return WaveSpeedClient(settings, model=model)
    raise ValueError(f"Fournisseur de clips inconnu : {provider!r}")
