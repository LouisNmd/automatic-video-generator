"""Progress events: what the engine is doing, for whoever listens (the app, through the worker).

The engine works the same with or without a listener: :func:`emit` does
nothing when nobody listens. A listener is attached for the duration of a
command with :func:`listening`; it receives plain dictionaries that can be
written as JSON lines.

Listeners are process-wide (not context variables) on purpose: key frames and
clips are made in worker threads, which must reach the same listener.

Event types (``type`` field), each with an ``at`` timestamp:

- ``run``: a run folder was created (``run``: folder name, ``path``);
- ``step``: ``step``, ``status`` (``started`` / ``done`` / ``failed``), ``detail`` or ``error``;
- ``scene``: progress inside a step, ``step`` (``voice``, ``visuals``, ``clips``),
  ``scene`` (index, or a cast member id with ``cast: true``), ``status``
  (``started``, ``done``, ``reused``, ``failed``; for clips also ``created``,
  ``pending``, ``resumed``), and optional ``detail``, ``error``, ``task_id``;
- ``progress``: free text inside a step, ``step``, ``detail``, and for some steps a stable ``phase``
  (script: ``writing`` | ``review`` | ``rewriting``; factcheck: ``search`` | ``report``; hook: ``writing`` |
  ``editing`` | ``viewer`` | ``author`` | ``ranking``) and, when the whole task knows it, ``fraction`` (0 to 1);
- ``log``: a log message (worker only), ``level``, ``message``;
- ``result`` / ``error``: the end of a worker command (see :mod:`.worker`).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from loguru import logger

Event = dict[str, Any]
Listener = Callable[[Event], None]

_lock = threading.RLock()
_listeners: list[Listener] = []


def timestamp() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def emit(kind: str, **data: Any) -> None:
    """Send an event to every listener; never raises (a broken listener must not stop a step)."""
    if not _listeners:
        return
    event: Event = {"type": kind, "at": timestamp(), **{k: v for k, v in data.items() if v is not None}}
    with _lock:
        listeners = list(_listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as e:  # pragma: no cover - defensive
                logger.debug(f"Écouteur d'événements en échec : {e}")


@contextmanager
def listening(listener: Listener | None) -> Iterator[None]:
    """Attach ``listener`` while the block runs (``None``: nothing to do)."""
    with _lock:
        # Nested commands (generate → resume) attach the same listener once.
        if listener is None or any(existing is listener for existing in _listeners):
            listener = None
        else:
            _listeners.append(listener)
    if listener is None:
        yield
        return
    try:
        yield
    finally:
        with _lock:
            _listeners.remove(listener)


def step(name: str, status: str, **data: Any) -> None:
    emit("step", step=name, status=status, **data)


def progress(step_name: str, detail: str, phase: str | None = None, *, fraction: float | None = None) -> None:
    """Free-text progress inside a step (``Prise ElevenLabs en cours``…).

    ``phase`` is a stable identifier of what the step is doing (``writing``, ``review``, ``rewriting`` for the script;
    ``search``, ``report`` for the fact-check), so that the page never depends on a French sentence (#229). It is
    left out of the event when absent. ``fraction`` (0 to 1) is the part of the whole task done: the page draws its
    bar from it, never from the numbers of the sentence.
    """
    emit("progress", step=step_name, detail=detail, phase=phase, fraction=fraction)


def scene(step_name: str, index: int | str, status: str, **data: Any) -> None:
    """Progress of one scene (index) or one cast member (id) inside a step."""
    if isinstance(index, str) and index.isdigit():
        index = int(index)
    elif isinstance(index, str):
        data["cast"] = True
    emit("scene", step=step_name, scene=index, status=status, **data)
