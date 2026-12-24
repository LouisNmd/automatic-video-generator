"""Refused layer drawings (#257): journal of the refusals, « garder quand même », free recheck. No network."""
# ruff: noqa: F811 (the fixtures of the other test modules are used by name)

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

pytest.importorskip("cv2")

from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import costs
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.run_lock import run_lock
from video_pipeline.engines.images.layers import checks, refusals
from video_pipeline.engines.images.layers.generator import LAYERS_DIR, LayerGenerator
from video_pipeline.engines.images.layers.models import LayerEntry
from video_pipeline.engines.images.visuals import history

from . import test_layers_drawings as d
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_engine2d_api import _drawn_run
from .test_layers import FakeGemini, journal, make, make_script, run  # noqa: F401

SCRIPT = make_script()


def _refuse_scene(run: tuple[Path, Path]) -> tuple[LayerGenerator, FakeGemini, Path, Path]:
    """A run where the whole pictures are refused: kept in place and listed (one call, #275)."""
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad={"scene": 9})
    with costs.context(run_dir, "visuals"):
        gen.generate(SCRIPT, visuals)
    return gen, ai, run_dir, visuals


def test_a_refused_drawing_leaves_one_line_with_its_measures_and_nothing_is_set_aside(
    run: tuple[Path, Path],
) -> None:
    gen, _ai, run_dir, visuals = _refuse_scene(run)
    layers = visuals / LAYERS_DIR
    lines = [x for x in refusals.read_journal(layers) if x["layer"] == "scene:3"]
    assert [x["attempt"] for x in lines] == [1], "one call, one line"
    first = lines[0]
    assert first["kind"] == "scene" and first["date"]
    assert first["refusals"][0]["code"] and first["refusals"][0]["french"]
    assert (layers / refusals.REFUSALS).read_text(encoding="utf-8").count("\n") >= 1
    assert str(run_dir) not in (layers / refusals.REFUSALS).read_text(encoding="utf-8"), "no absolute path in a run"
    # The only try is the drawing: nothing is set aside, no .new file is left.
    assert not (layers / "_refusés").exists() and not list(layers.glob("*.new*.png"))
    assert (layers / gen.load_index(visuals).layers["scene:3"].file).is_file()


def test_keeping_a_refused_drawing_is_free_and_it_is_never_drawn_again(run: tuple[Path, Path]) -> None:
    gen, ai, run_dir, visuals = _refuse_scene(run)
    paid = len(journal(run_dir))
    index = gen.load_index(visuals)
    assert index.layers["scene:3"].refused

    done = gen.keep(SCRIPT, visuals, "scene:3")
    kept = gen.load_index(visuals).layers["scene:3"]
    assert kept.origin == "kept" and not kept.refused and kept.refusals, "the reasons stay as an opinion"
    assert done.layer == "scene:3"
    assert len(journal(run_dir)) == paid, "keeping costs nothing"

    calls = len(ai.calls)
    ai.bad = {}
    with costs.context(run_dir, "visuals"), contextlib.suppress(RuntimeError):
        gen.generate(SCRIPT, visuals)
    assert "scene" not in ai.kinds()[calls:], "a kept drawing is never drawn again by « Tout dessiner »"
    assert gen.load_index(visuals).layers["scene:3"].origin == "kept"

    # Only an explicit redraw replaces it, and the old file goes to the history first.
    with costs.context(run_dir, "visuals"), contextlib.suppress(RuntimeError):
        gen.generate(SCRIPT, visuals, redraw={"scene:3"})
    assert "scene" in ai.kinds()[calls:]
    stem = visuals / LAYERS_DIR / Path(kept.file).with_suffix("").name
    assert history.versions(visuals, stem), "the kept drawing was put aside, not lost"


def test_keeping_refuses_what_is_not_refused_or_unknown(run: tuple[Path, Path]) -> None:
    gen, _ai, _run_dir, visuals = _refuse_scene(run)
    with pytest.raises(ValueError, match="Dessin inconnu"):
        gen.keep(SCRIPT, visuals, "nope")
    good = next(k for k, v in gen.load_index(visuals).layers.items() if not v.refusals)
    with pytest.raises(ValueError, match="n'est pas refusé"):
        gen.keep(SCRIPT, visuals, good)


def _strict(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rule that refuses every whole picture (as a threshold too hard would)."""
    monkeypatch.setattr(checks, "_has_movable_zone", lambda img: False)


def test_rechecking_accepts_what_passes_now_without_any_call_and_leaves_the_kept_and_dropped_ones(
    run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings)
    _strict(monkeypatch)
    with costs.context(run_dir, "visuals"):
        gen.generate(SCRIPT, visuals)
    index = gen.load_index(visuals)
    refused = sorted(k for k, v in index.layers.items() if v.refused)
    assert refused == ["scene:3", "scene:6"]
    gen.keep(SCRIPT, visuals, refused[0])
    index = gen.load_index(visuals)
    calls, paid = len(ai.calls), len(journal(run_dir))

    monkeypatch.undo()  # the rule is fixed
    found = gen.recheck(SCRIPT, visuals)
    assert sorted(found.accepted) == refused[1:], "only the drawings still refused are checked again"
    assert len(ai.calls) == calls and len(journal(run_dir)) == paid, "no call, no cost"
    after = gen.load_index(visuals).layers
    assert not any(after[k].refusals for k in refused[1:])
    assert after[refused[0]].origin == "kept" and after[refused[0]].refusals


def test_rechecking_keeps_the_refusal_with_the_new_reasons_and_measures(
    run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, _ = make(settings)
    _strict(monkeypatch)
    with costs.context(run_dir, "visuals"):
        gen.generate(SCRIPT, visuals)
    before = len(refusals.read_journal(visuals / LAYERS_DIR))
    found = gen.recheck(SCRIPT, visuals)
    assert found.accepted == [] and len(found.still_refused) == 2
    new = refusals.read_journal(visuals / LAYERS_DIR)[before:]
    assert len(new) == 2 and {x["attempt"] for x in new} == {0}, "a recheck is journaled as try 0"


def test_the_report_groups_by_kind_and_code_and_old_runs_have_none(tmp_path: Path) -> None:
    layers = tmp_path / "layers"
    assert refusals.report(layers).lines == 0 and "Aucun refus" in refusals.render(refusals.report(layers))
    line = {
        "layer": "standing:a",
        "kind": "standing",
        "attempt": 1,
        "refusals": [{"code": "bord", "french": "dessin coupé par le bord (droite)", "soft": False}],
        "measures": {"contact_droite": 0.2},
    }
    refusals.write_journal(layers, line)
    refusals.write_journal(layers, line | {"layer": "standing:b", "measures": {"contact_droite": 0.4}})
    (layers / refusals.REFUSALS).open("a", encoding="utf-8").write("not json\n")  # a damaged line is skipped
    found = refusals.report(layers)
    assert found.lines == 2 and [k.kind for k in found.kinds] == ["standing"]
    kind = found.kinds[0]
    assert kind.drawings == 2 and kind.codes[0].code == "bord" and kind.codes[0].count == 2
    spread = kind.codes[0].measures[0]
    assert (spread.low, spread.median, spread.high) == (0.2, pytest.approx(0.3), 0.4)
    text = refusals.render(found)
    assert "standing (2 dessins)" in text and "bord : 2 fois" in text and "contact_droite" in text


# ---------------------------------------------------------------------------------------------- the app


def _refused_run(workdir: Path) -> Path:
    run_dir = _drawn_run(workdir, draw=False)
    visuals = run_dir / "visuals"
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad={"scene": 9})
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(SCRIPT, visuals)
    return run_dir


def test_the_app_keeps_a_refused_drawing_for_free_and_says_so(
    app: tuple[TestClient, AppContext, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    run_dir = _refused_run(workdir)
    base = f"/api/runs/{run_dir.name}/layers"
    views = {v["id"]: v for v in http.get(base).json()}
    assert views["scene:3"]["status"] == "refused" and views["scene:3"]["reasons"]

    assert http.put(f"{base}/keep", json={"layer": "nope"}).status_code == 422
    done = http.put(f"{base}/keep", json={"layer": "scene:3"})  # no ``confirmed``: it is free
    assert done.status_code == 200
    kept = done.json()["layer"]
    assert kept["status"] == "kept" and kept["reasons"], "the reasons are still shown, as an opinion"
    assert http.put(f"{base}/keep", json={"layer": "scene:3"}).status_code == 200, "keeping twice is harmless"
    good = next(k for k, v in views.items() if v["status"] == "accepted")
    assert http.put(f"{base}/keep", json={"layer": good}).status_code == 422
    with run_lock(run_dir, "assemble"):
        assert http.put(f"{base}/keep", json={"layer": "scene:3"}).status_code == 409


def test_the_app_rechecks_and_reports_for_free(
    app: tuple[TestClient, AppContext, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    run_dir = _refused_run(workdir)
    base = f"/api/runs/{run_dir.name}/layers"
    report = http.get(f"{base}/refusals").json()
    assert report["lines"] >= 1 and report["kinds"][0]["kind"] == "scene"
    before = (run_dir / "costs.jsonl").read_bytes() if (run_dir / "costs.jsonl").exists() else b""
    found = http.post(f"{base}/recheck")
    assert found.status_code == 200 and "scene:3" in found.json()["still_refused"]
    after = (run_dir / "costs.jsonl").read_bytes() if (run_dir / "costs.jsonl").exists() else b""
    assert after == before, "a recheck costs nothing"
    with run_lock(run_dir, "assemble"):
        assert http.post(f"{base}/recheck").status_code == 409
    old = workdir / "output" / "20261215_000000_old"
    (old / "visuals").mkdir(parents=True)
    rs.RunState(topic="Ancien").save(old)
    (old / "script.json").write_text(json.dumps(SCRIPT), encoding="utf-8")
    assert http.get(f"/api/runs/{old.name}/layers/refusals").json() == {"lines": 0, "kinds": []}


def test_a_new_origin_is_an_addition_old_indexes_load(tmp_path: Path) -> None:
    entry = LayerEntry.model_validate({"key": "k", "kind": "decor", "file": "decor_x.png", "refusals": ["x"]})
    assert entry.origin == "generated" and entry.refused
    assert LayerEntry.model_validate({**entry.model_dump(), "origin": "kept"}).refused is False


def test_the_index_of_an_old_run_with_a_gesture_still_loads(tmp_path: Path) -> None:
    """#279: the drawings of the removed « gesture » plan stay readable (and on disk), nothing plans them any more."""
    from video_pipeline.engines.images.layers.models import LEGACY_KINDS, LayersIndex

    raw = {
        "layers": {
            "hand:crank": {"key": "k", "kind": "hand_held", "file": "hand_crank.png", "sha256": "a"},
            "hand:crank:open": {"key": "k", "kind": "hand_open", "file": "hand_crank_open.png", "sha256": "b"},
            "decor:desk+crank@gear": {"key": "k", "kind": "decor_object", "file": "d.png", "sha256": "c"},
        },
        "scenes": {"14": {"recipe": "gesture", "layers": ["decor:desk+crank@gear", "hand:crank"]}},
    }
    index = LayersIndex.model_validate(raw)
    assert {e.kind for e in index.layers.values()} <= LEGACY_KINDS
    assert checks.check_layer("hand_held", d.decor()) == [], "a legacy kind is never checked"
