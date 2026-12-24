"""The bug report says what failed and never carries a key nor a path of the computer (#264)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from video_pipeline.app import server
from video_pipeline.app.bug_report import MAX_CHARS, build_report
from video_pipeline.core import run_state as rs
from video_pipeline.core import task_log
from video_pipeline.core.config import Settings
from video_pipeline.core.redact import MASK, redact

from .test_app_actions import app  # noqa: F401  (fixture)
from .test_app_api import keychain, support  # noqa: F401

SECRET = "my-very-secret-value-0001"
FAKES = [
    "sk-ant-api03-abcdefghij",
    "AIzaSyA1234567890abcdef",
    "Bearer abc.def.ghi",
    "x-api-key: zzz999",
    "api_key=qwerty",
]


def _run(tmp_path: Path) -> Path:
    run = tmp_path / "output" / "20261222_100000_le-roi-qui-ne-voulait-pas-de-sa-couronne"
    run.mkdir(parents=True)
    state = rs.RunState(topic="Le roi")
    state.steps["voice"].status = "failed"
    state.steps["voice"].error = f"401 {SECRET} {tmp_path}/output"
    state.save(run)
    return run


def _tree(run: Path) -> dict[str, int]:
    return {str(p): p.stat().st_mtime_ns for p in run.rglob("*")}


def test_no_key_nor_path_survives_anywhere(tmp_path: Path) -> None:
    run = _run(tmp_path)
    task_log.append(
        run,
        {
            "label": "Calques",
            "status": "failed",
            "ended_at": "2030-01-01T10:00:00",
            "args": [SECRET],
            "error": {"kind": "E", "message": " ".join([SECRET, *FAKES, "/Users/jeanne/Movies"])},
        },
    )
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "pipeline.log").write_text(
        f"2030-01-01 10:00:00.000 | ERROR    | a:b:1 - {SECRET} token=abcd1234\n", encoding="utf-8"
    )
    before = _tree(run)
    report = build_report(Settings(), run, secrets=[SECRET], workdir=tmp_path, note="Rien ne marche")
    for leak in (
        SECRET,
        "sk-ant-api03",
        "AIzaSy",
        "abc.def.ghi",
        "zzz999",
        "qwerty",
        "abcd1234",
        "jeanne",
        str(tmp_path),
    ):
        assert leak not in report.text, leak
    assert "Rien ne marche" in report.text and "tâche « Calques »" in report.text and "étape voice" in report.text
    assert run.name in report.text, "a folder name is not a key"
    assert report.title.startswith("[tâche « Calques »]")
    assert _tree(run) == before


def test_a_huge_log_is_cut_first_and_the_errors_stay(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (tmp_path / "logs").mkdir()
    line = "2030-01-01 10:00:00.000 | WARNING  | a:b:1 - " + "x " * 200 + "\n"
    (tmp_path / "logs" / "pipeline.log").write_text(line * 5000, encoding="utf-8")
    report = build_report(Settings(), run, workdir=tmp_path)
    assert report.size == len(report.text) <= MAX_CHARS
    assert "lignes de journal omises" in report.text and "étape voice" in report.text and "## Contexte" in report.text


def test_an_empty_or_broken_folder_still_gives_a_report(tmp_path: Path) -> None:
    (tmp_path / "v").mkdir()
    assert "non disponible" in build_report(Settings(), tmp_path / "v", workdir=tmp_path).text


def test_only_the_last_tasks_are_kept_and_a_broken_line_is_skipped(tmp_path: Path) -> None:
    for i in range(task_log.KEPT + 1):
        task_log.append(tmp_path, {"id": i})
    with (tmp_path / task_log.TASKS).open("a", encoding="utf-8") as handle:
        handle.write("{broken\n")
    assert [r["id"] for r in task_log.read(tmp_path)] == list(range(1, task_log.KEPT + 1))


def test_the_scene_shown_is_written_one_based_and_alone(tmp_path: Path) -> None:
    run = _run(tmp_path)
    script = {"scenes": [{"text": "Première phrase."}, {"text": "Seconde phrase."}]}
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    text = build_report(Settings(), run, scene=1, workdir=tmp_path).text
    assert "Scène affichée : 2 (image fixe) « Seconde phrase. »" in text and "Première phrase" not in text


def test_redact_leaves_ordinary_words() -> None:
    assert redact("La scène 3 a échoué.") == "La scène 3 a échoué."
    assert redact("clé abcdefgh12345", ["abcdefgh12345"]) == f"clé {MASK}"


def test_the_routes_are_free_and_a_task_leaves_its_line(app: tuple) -> None:  # noqa: F811
    http: TestClient = app[0]
    ctx: server.AppContext = app[1]
    workdir: Path = app[2]
    run = _run(workdir)
    job = ctx.jobs.start(["resume", str(run)], "Reprendre", run=run.name)
    ctx.jobs.wait(job.id)
    time.sleep(0.05)
    assert [r["label"] for r in task_log.read(run)] == ["Reprendre"]
    assert str(workdir) not in json.dumps(task_log.read(run))
    answer = http.post(f"/api/runs/{run.name}/bug-report", json={"note": "Vu"})
    assert answer.status_code == 200 and "Vu" in answer.json()["text"]
    assert http.post("/api/bug-report", json={}).status_code == 200
