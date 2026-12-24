"""How the app runs engine tasks: its own executable again, in worker mode, one subprocess per task.

The packaged app relaunches itself (``Video Generator worker …``); from the
repository, the current Python runs ``-m video_pipeline.main worker …``.
The keys of the keychain are added to the subprocess environment, and only
there; any key inherited from the app's own environment is dropped first,
so a key deleted in the settings is really gone for the next task.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from ..core.run_lock import is_locked
from .keys import KEY_NAMES, worker_environment
from .store import settings_path


def worker_argv(*args: str, settings_json: Path | None = None) -> list[str]:
    """Command line of a worker task running ``video-gen <args>`` with the app's settings."""
    settings_json = settings_json or settings_path()
    if getattr(sys, "frozen", False):
        base = [sys.executable, "worker"]
    else:
        base = [sys.executable, "-m", "video_pipeline.main", "worker"]
    return [*base, "--settings-json", str(settings_json), *args]


def worker_env(workdir: Path, keys: dict[str, str] | None = None) -> dict[str, str]:
    """Environment of a worker task: app mode, the working folder, and the keys of the keychain."""
    env = {name: value for name, value in os.environ.items() if name not in KEY_NAMES}
    env |= {
        "VIDEO_GEN_APP": "1",
        "VIDEO_GEN_DATA": str(workdir),
        "PYTHONUNBUFFERED": "1",
    }
    env |= worker_environment() if keys is None else keys
    return env


# --------------------------------------------------------------------- task registry


class JobEvent(BaseModel):
    """One line written by the worker (``type`` and the event's own fields)."""

    model_config = ConfigDict(extra="allow")
    type: str
    at: str | None = None


class JobError(BaseModel):
    kind: str
    message: str


class JobView(BaseModel):
    id: str
    #: What was asked, in French ("Animer", "Refaire la voix"…).
    label: str
    command: list[str]
    run: str | None = None
    status: Literal["running", "done", "failed", "stopped"]
    started_at: str
    ended_at: str | None = None
    error: JobError | None = None
    #: Data of the final ``result`` event (themes for ``suggest``…).
    result: Any = None
    events: list[JobEvent] = Field(default_factory=list)
    #: Last lines written on stderr (useful when the worker crashed before writing its error).
    stderr: list[str] = Field(default_factory=list)


class RunBusyError(RuntimeError):
    """A task is already working on this run."""


@dataclass
class Job:
    id: str
    label: str
    command: list[str]
    run: str | None
    process: subprocess.Popen[str]
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    ended_at: str | None = None
    status: Literal["running", "done", "failed", "stopped"] = "running"
    error: JobError | None = None
    result: Any = None
    events: list[dict[str, Any]] = field(default_factory=list)
    stderr: deque[str] = field(default_factory=lambda: deque(maxlen=60))
    stop_requested: bool = False
    #: The thread reading stdout: it is the one that sets the final status (stop waits for it).
    reader: threading.Thread | None = None
    stderr_reader: threading.Thread | None = None

    def view(self, events: bool = True) -> JobView:
        return JobView(
            id=self.id,
            label=self.label,
            command=self.command,
            run=self.run,
            status=self.status,
            started_at=self.started_at,
            ended_at=self.ended_at,
            error=self.error,
            result=self.result,
            events=[JobEvent.model_validate(e) for e in self.events] if events else [],
            stderr=list(self.stderr),
        )


#: Builds the command line of a task from the worker arguments (replaced in the tests).
ArgvBuilder = Callable[[list[str]], list[str]]


class JobRegistry:
    """Engine tasks started by the app: one worker subprocess each, at most one per run.

    The registry refuses a second task on a run that already has one (and the
    worker itself refuses a run whose ``run.lock`` is held, e.g. by the CLI),
    so a double click never pays twice. Tasks go on when the user changes page;
    their events are kept in memory (the last :attr:`max_events`).
    """

    max_events = 2000

    def __init__(self, argv: ArgvBuilder | None = None, env: Callable[[], dict[str, str]] | None = None) -> None:
        #: Called when a task ends, before its status changes (the server records it in the video's folder).
        self.on_end: Callable[[Job, str], None] | None = None
        self._argv = argv or (lambda args: worker_argv(*args))
        self._env = env
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    # ----------------------------------------------------------------- queries

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def all(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda job: job.started_at, reverse=True)

    def running(self) -> list[Job]:
        return [job for job in self._jobs.values() if job.status == "running"]

    def running_count(self) -> int:
        return len(self.running())

    def running_for(self, run: str) -> Job | None:
        return next((job for job in self.running() if job.run == run), None)

    # ----------------------------------------------------------------- control

    def start(self, args: list[str], label: str, run: str | None = None, run_dir: Path | None = None) -> Job:
        """Start ``video-gen worker <args>``.

        Raises:
            RunBusyError: if a task of this app, or any other command (``run.lock``), works on ``run``.
        """
        with self._lock:
            busy = run is not None and self.running_for(run) is not None
            if busy or (run_dir is not None and is_locked(run_dir)):
                raise RunBusyError("Ce run est déjà en cours de traitement : attendez la fin de la tâche en cours.")
            env = self._env() if self._env else os.environ.copy()
            process = subprocess.Popen(
                self._argv(args),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                env=env,
                start_new_session=True,
            )
            job = Job(id=uuid.uuid4().hex[:12], label=label, command=args, run=run, process=process)
            self._jobs[job.id] = job
        # stderr first: the other thread waits for it, and a worker can crash before the next line.
        job.stderr_reader = threading.Thread(target=self._read_stderr, args=(job,), daemon=True)
        job.stderr_reader.start()
        job.reader = threading.Thread(target=self._read_stdout, args=(job,), daemon=True)
        job.reader.start()
        return job

    def stop(self, job_id: str, grace: float = 5.0) -> Job:
        """Kill the task's process. Clip tasks already created keep running at the provider."""
        job = self._jobs[job_id]
        if job.status != "running":
            return job
        job.stop_requested = True
        job.process.terminate()
        try:
            job.process.wait(grace)
        except subprocess.TimeoutExpired:
            job.process.kill()
            job.process.wait(grace)
        # The status is set by the reading thread once the output is read: answering before it would say
        # « running » for a task that was just stopped (#214).
        if job.reader is not None:
            job.reader.join(grace)
        return job

    def wait(self, job_id: str, timeout: float = 60.0) -> Job:
        """Wait until the task has ended and its output has been read (tests, smoke test)."""
        job = self._jobs[job_id]
        deadline = time.monotonic() + timeout
        while job.status == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
        return job

    # ----------------------------------------------------------------- reading

    def _read_stdout(self, job: Job) -> None:
        assert job.process.stdout is not None
        for line in job.process.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                job.stderr.append(line)
                continue
            if not isinstance(event, dict) or "type" not in event:
                continue
            if event["type"] == "run" and event.get("run"):
                job.run = str(event["run"])
            if event["type"] == "result":
                job.result = event.get("data")
                if event.get("run"):
                    job.run = job.run or str(event["run"])
            if event["type"] == "error":
                job.error = JobError(kind=str(event.get("kind") or "Error"), message=str(event.get("message") or ""))
            job.events.append(event)
            if len(job.events) > self.max_events:
                del job.events[: len(job.events) - self.max_events]
        code = job.process.wait()
        job.ended_at = datetime.now().isoformat(timespec="seconds")
        # The end of stderr is read by another thread: wait for it, or the message of a crash would miss its
        # last lines (and « failed » would be visible before its error is set).
        if job.stderr_reader is not None:
            job.stderr_reader.join(5)
        if job.stop_requested:
            status: Literal["done", "failed", "stopped"] = "stopped"
        elif code == 0 and job.error is None:
            status = "done"
        else:
            status = "failed"
            if job.error is None:
                tail = " ".join(list(job.stderr)[-3:])
                job.error = JobError(kind="Crash", message=f"La tâche s'est arrêtée (code {code}). {tail}".strip())
        if self.on_end is not None:
            try:
                self.on_end(job, status)
            except Exception as e:  # keeping a trace must never make a task fail
                logger.warning(f"Tâche non enregistrée dans tasks.jsonl : {e}")
        job.status = status  # last: whoever sees the final status sees the whole outcome

    @staticmethod
    def _read_stderr(job: Job) -> None:
        assert job.process.stderr is not None
        for line in job.process.stderr:
            if line.strip():
                job.stderr.append(line.rstrip())


def task_record(job: Job, status: str, clean: Callable[[str], str]) -> dict[str, Any]:
    """One line of ``tasks.jsonl`` (#264); ``clean`` removes keys and local paths from every text."""
    events = [
        {k: clean(str(e[k]))[:200] for k in ("type", "step", "status", "detail", "message", "error") if e.get(k)}
        for e in job.events[-5:]
    ]
    error = job.error
    return {
        "id": job.id,
        "label": clean(job.label),
        "args": [clean(a) for a in job.command],
        "status": status,
        "started_at": job.started_at,
        "ended_at": job.ended_at,
        "error": {"kind": error.kind, "message": clean(error.message)[:2000]} if error else None,
        "stderr": [clean(line)[:300] for line in list(job.stderr)[-20:]],
        "last_events": events,
    }
