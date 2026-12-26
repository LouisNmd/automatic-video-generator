"""Send the independent questions of one judging step together, and say how far the search is (#526).

A search makes about 53 calls to Claude. Sent one after the other they took eight minutes; within one step (viewer,
author, comparisons) none depends on another, so they leave together. The threads only make the call: verdicts,
points and warnings are written by the caller, in the order of the candidates, so that ``hook.json`` does not depend
on which answer came first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from time import monotonic
from typing import TypeVar

from loguru import logger

from ...core import events

__all__ = ["PARALLEL_CALLS", "SHARES", "Progress", "together"]

#: Calls to Claude in flight at once. Enough to turn 13 or 30 calls into two or four waves, few enough to stay
#: under the request limit of an account; the SDK already waits and retries on a 429.
PARALLEL_CALLS = 8

#: The part of the one progress bar each step takes, from where to where. Writing is one long call: the bar waits.
SHARES = {
    "writing": (0.0, 0.35),
    "editing": (0.35, 0.45),
    "viewer": (0.45, 0.65),
    "author": (0.65, 0.75),
    "ranking": (0.75, 1.0),
}
_LABELS = {
    "writing": "Écriture des accroches",
    "editing": "Relecture",
    "viewer": "Avis d'un spectateur",
    "author": "Contrôle avec le récit",
    "ranking": "Comparaison",
}

R = TypeVar("R")


class Progress:
    """One bar for the whole search, and in the log what each step took."""

    def __init__(self) -> None:
        self._fraction = 0.0
        self._output_tokens = 0.0
        self._calls = 0

    def listen(self, event: events.Event) -> None:
        """Count the calls as their cost is recorded."""
        if event.get("type") == "cost" and event.get("service") == "claude":
            self._calls += 1
            self._output_tokens += float(event.get("quantity", {}).get("output_tokens", 0))

    def say(self, phase: str, done: int = 0, total: int = 0) -> None:
        low, high = SHARES[phase]
        text = _LABELS[phase] + (f" : {done} sur {total}" if total else "")
        self._fraction = max(self._fraction, low + (high - low) * (done / total if total else 0.0))
        events.progress("hook", text, phase, fraction=round(self._fraction, 3))

    @contextmanager
    def step(self, phase: str) -> Iterator[None]:
        """Time a step and count its calls and output tokens: what the decision on the thinking level needs."""
        calls, tokens, started = self._calls, self._output_tokens, monotonic()
        try:
            yield
        finally:
            if self._calls > calls:
                logger.info(
                    f"Accroche, {_LABELS[phase].lower()} : {monotonic() - started:.0f} s, "
                    f"{self._calls - calls} appel(s), {self._output_tokens - tokens:.0f} jetons de sortie"
                )


def together(calls: Sequence[Callable[[], R]], on_done: Callable[[int], None]) -> list[R | Exception]:
    """Make ``calls`` side by side; answers (or the error of each) in the order of ``calls``.

    ``on_done`` is told, in the calling thread, how many have answered. When the caller is interrupted, the calls not
    yet sent are dropped; those already sent are billed, as a single call would be.
    """
    pool = ThreadPoolExecutor(max_workers=PARALLEL_CALLS)
    try:
        futures = [pool.submit(call) for call in calls]
        for done, _ in enumerate(as_completed(futures), start=1):
            on_done(done)
        answers: list[R | Exception] = []
        for future in futures:
            try:
                answers.append(future.result())
            except Exception as e:
                answers.append(e)
        return answers
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
