"""The judging calls of a hook search leave together, and the result does not depend on who answers first (#526)."""

from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import costs, events
from video_pipeline.core.config import Settings
from video_pipeline.engines.hook import waves
from video_pipeline.engines.hook.hook_engine import HookEngine, run_hook
from video_pipeline.engines.hook.models import HookResult, ViewerReading

from .test_hook_engine import FakeLLM, _run, cand, good_viewer, report

TEXTS = [
    "Il garde la clé.",
    "Ce roi garde une clé.",
    "La clé reste chez lui.",
    "Il cache une clé.",
    "Un roi part avec la clé.",
    "Il emporte sa clé.",
]


class Slow(FakeLLM):
    """Answers each schema after a delay: fixed, or drawn so that answers come back in any order."""

    def __init__(self, delay: float = 0.0, shuffle: int | None = None) -> None:
        super().__init__([cand(text) for text in TEXTS])
        self.delay = delay
        self.random = None if shuffle is None else random.Random(shuffle)
        self.in_flight = self.most = 0
        self.lock = threading.Lock()

    def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
        with self.lock:
            self.in_flight += 1
            self.most = max(self.most, self.in_flight)
            wait = self.delay if self.random is None else self.random.random() * 0.01
        time.sleep(wait)
        try:
            return super().parse(system, user, schema, **kwargs)
        finally:
            with self.lock:
                self.in_flight -= 1


def search(llm: FakeLLM, settings: Settings) -> HookResult:
    script = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
    return HookEngine(settings, llm).run(script, report())  # type: ignore[arg-type]


def test_the_judging_takes_waves_not_calls(tmp_path: Path) -> None:
    llm = Slow(delay=0.1)
    started = time.monotonic()
    run_hook(_run(tmp_path), Settings(), llm)  # type: ignore[arg-type]
    elapsed = time.monotonic() - started
    calls = len(llm.calls)
    assert calls > 20 and llm.most == waves.PARALLEL_CALLS
    assert elapsed < calls * 0.1 * 0.5, f"{calls} calls of 0.1 s took {elapsed:.1f} s"


def test_the_result_does_not_depend_on_the_order_of_the_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Failing(Slow):
        def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
            answer = super().parse(system, user, schema, **kwargs)
            if schema is ViewerReading and "Il cache une clé." in str(user):
                raise ValueError("illisible")
            return answer

    def dump(llm: FakeLLM, workers: int) -> str:
        monkeypatch.setattr(waves, "PARALLEL_CALLS", workers)
        llm.prefer = "emporte"
        return search(llm, Settings()).model_dump_json()

    in_series = dump(Failing(), 1)
    for seed in range(3):
        assert dump(Failing(shuffle=seed), 8) == in_series
    result = HookResult.model_validate_json(in_series)
    refused = [e for e in result.entries if e.stage == "viewer"]
    assert [e.text for e in refused] == ["Il cache une clé."], "an unusable answer only loses its own candidate"


def test_a_definitive_rate_limit_is_said_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    class Limited(Slow):
        def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
            if schema is ViewerReading and "Il cache une clé." in str(user):
                raise ValueError("429")
            return super().parse(system, user, schema, **kwargs)

    monkeypatch.setattr("video_pipeline.engines.hook.hook_engine.rate_limited", lambda e: str(e) == "429")
    warnings = search(Limited(), Settings()).warnings
    assert any("sans avoir été jugée : limite de débit d'Anthropic" in w for w in warnings)


def test_every_call_is_recorded_once_at_the_hook_step(tmp_path: Path) -> None:
    class Paying(Slow):
        def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
            answer = super().parse(system, user, schema, **kwargs)
            costs.record("claude", 0.001, model="m", quantity={"output_tokens": 10})
            return answer

    run_dir, llm = _run(tmp_path), Paying(delay=0.005)
    run_hook(run_dir, Settings(), llm)  # type: ignore[arg-type]
    entries = costs.load_entries(run_dir / "costs.jsonl")
    assert len(entries) == len(llm.calls) and {e.step for e in entries} == {"hook"}


def test_a_stop_during_the_judging_sends_no_new_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waves, "PARALLEL_CALLS", 2)
    llm = Slow(delay=0.05)

    def stop(event: events.Event) -> None:
        if event.get("phase") == "viewer" and "1 sur" in str(event.get("detail")):
            raise KeyboardInterrupt

    with events.listening(stop), pytest.raises(KeyboardInterrupt):
        search(llm, Settings())
    time.sleep(0.3)
    sent = [name for name, _, _ in llm.calls if name == "ViewerReading"]
    assert len(sent) <= 4 < len(TEXTS) + 1


@pytest.mark.parametrize("viewer", [good_viewer(), good_viewer().model_copy(update={"humor": True})])
def test_the_bar_never_goes_back(viewer: ViewerReading) -> None:
    """Also when no hook survives: the later steps are then skipped."""
    llm = Slow(shuffle=1)
    llm.viewer = viewer
    seen: list[dict[str, Any]] = []
    with events.listening(seen.append):
        result = search(llm, Settings())
    progress = [e for e in seen if e["type"] == "progress"]
    fractions = [e["fraction"] for e in progress]
    assert fractions == sorted(fractions) and fractions[0] >= 0 and fractions[-1] <= 1
    assert progress[0]["detail"] == "Écriture des accroches" and progress[0]["step"] == "hook"
    if result.finalists:
        assert fractions[-1] == 1 and progress[-1]["detail"].startswith("Comparaison : ")
