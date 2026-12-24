"""Run page API: aggregated view of a run, incomplete and old runs, media with Range, live refresh."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.run_detail import build_detail, watch_run
from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.hashing import sha256_file
from video_pipeline.engines.factcheck.fact_checker import script_hash

from .test_app_api import client, keychain, make_run, support  # noqa: F401
from .test_pipeline import SCRIPT


def full_run(output: Path, name: str = "20261208_100000_roi") -> Path:
    run = make_run(output, name)
    script = json.loads(json.dumps(SCRIPT))
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    visuals = run / "visuals"
    (visuals / "cast").mkdir()
    (visuals / "cast" / "roi.png").write_bytes(b"roi")
    (visuals / "scene_00.png").write_bytes(b"\x89PNG fake")
    (visuals / "scene_01.jpg").write_bytes(b"dropped by hand")
    index = {
        "cast": {
            "roi": {
                "key": "k",
                "file": "cast/roi.png",
                "sha256": sha256_file(visuals / "cast" / "roi.png"),
                "prompt": "a king",
            }
        },
        "scenes": {
            "0": {"key": "k0", "file": "scene_00.png", "sha256": sha256_file(visuals / "scene_00.png"), "prompt": "p0"},
            "1": {"key": "k1", "file": "scene_01.png", "sha256": "an older generated image", "prompt": "p1"},
        },
    }
    (visuals / "index.json").write_text(json.dumps(index), encoding="utf-8")
    timeline = {
        "voice_engine": "edge-tts",
        "scenes": [
            {
                "index": i,
                "text": s["text"],
                "audio_path": "x",
                "start": i * 2.0,
                "duration": 2.0,
                "words": [
                    {"text": w, "start": i * 2.0 + j * 0.3, "end": i * 2.0 + j * 0.3 + 0.25}
                    for j, w in enumerate(s["text"].split())
                ],
            }
            for i, s in enumerate(script["scenes"])
        ],
    }
    (run / rs.TIMELINE).write_text(json.dumps(timeline), encoding="utf-8")
    (run / rs.VOICE).write_bytes(b"0123456789" * 10)
    clips = run / "clips"
    clips.mkdir()
    (clips / "scene_00.mp4").write_bytes(b"clip")
    (clips / "index.json").write_text(
        json.dumps(
            {
                "scenes": {
                    "0": {
                        "key": "a",
                        "status": "done",
                        "task_id": "t0",
                        "provider": "wavespeed",
                        "requested": 4,
                        "duration": 4.1,
                    },
                    "1": {"key": "b", "status": "pending", "task_id": "t1", "provider": "wavespeed", "requested": 4},
                }
            }
        ),
        encoding="utf-8",
    )
    report = {
        "script_hash": script_hash(script),
        "checks": [
            {
                "scene": 0,
                "claim": "Le roi mange",
                "verdict": "false",
                "explanation": "Non.",
                "correction": "",
                "source_numbers": [1],
            },
            {
                "scene": 1,
                "claim": "Il fronce",
                "verdict": "confirmed",
                "explanation": "Oui.",
                "correction": "",
                "source_numbers": [9],
            },
        ],
        "sources": [{"title": "Archives", "url": "https://example.org/a"}],
        "accepted_by_user": True,
    }
    (run / rs.FACTCHECK).write_text(json.dumps(report), encoding="utf-8")
    (run / rs.FINAL).write_bytes(b"final video")
    (run / "credits.txt").write_text(
        "Illustrations générées par IA (gemini)\nAnimations générées par IA (magi-2)\n", encoding="utf-8"
    )
    return run


def test_full_run_view(tmp_path: Path) -> None:
    run = full_run(tmp_path / "output")
    detail = build_detail(run, Settings())
    assert detail.title == "Test 👑" and detail.voice_engine == "edge-tts" and detail.duration == 6.0
    assert detail.target_duration == [35, 50]
    assert [c.id for c in detail.cast] == ["roi"] and detail.cast[0].image_kind == "generated"
    assert detail.cast[0].look == "old king, red cloak"
    first, second, third = detail.scenes
    assert first.beat == "hook" and first.shot and first.shot.camera == "static" and first.image_kind == "generated"
    assert first.image and first.image.path == "visuals/scene_00.png" and first.prompt == "p0"
    assert second.image_kind == "manual" and second.image and second.image.path == "visuals/scene_01.jpg"
    assert third.image_kind == "missing" and third.image is None
    assert first.words[0].text == "Première" and second.start == 2.0
    assert first.clip.status == "done" and first.clip.media and first.clip.media.path == "clips/scene_00.mp4"
    assert second.clip.status == "pending" and second.clip.task_id == "t1" and second.clip.media is None
    assert third.clip.status == "missing"
    fc = detail.factcheck
    assert fc and fc.false_count == 1 and fc.accepted_by_user and not fc.outdated
    assert fc.checks[0].verdict_label == "FAUX" and fc.checks[0].sources[0].url == "https://example.org/a"
    assert fc.checks[1].sources == [], "a source number out of range is ignored"
    assert detail.final and detail.caption and detail.caption.endswith("Illustrations et animations générées par IA.")
    assert "#h" in detail.caption
    assert not hasattr(detail, "checklist") and not hasattr(detail, "clips_estimate"), "removed from the page (#230)"
    assert detail.assembly_outdated is False, "no fingerprint recorded: nothing is claimed"
    assert "Images manquantes : scènes 2" in detail.missing
    assert detail.problems == []


def test_incomplete_and_old_runs_are_shown_without_crashing(tmp_path: Path) -> None:
    run = make_run(tmp_path / "output", "20261101_000000_vieux")
    (run / rs.SCRIPT).write_text(json.dumps({"title": "Vieux", "scenes": [{"text": "a", "visual_query": "x"}]}))
    (run / rs.FACTCHECK).write_text("{broken")
    detail = build_detail(run, Settings())
    assert detail.scenes[0].shot is None and detail.scenes[0].text == "a"
    assert "Pas encore de voix (timeline.json)" in detail.missing
    assert "Vidéo finale pas encore assemblée" in detail.missing
    assert any("factcheck.json illisible" in p for p in detail.problems)
    assert any("avant le format dessin animé" in p for p in detail.problems)

    empty = tmp_path / "output" / "20261102_000000_vide"
    empty.mkdir()
    rs.RunState(topic="vide").save(empty)
    detail = build_detail(empty, Settings())
    assert detail.topic == "vide" and "Pas encore de script" in detail.missing and detail.scenes == []


def test_outdated_factcheck_is_flagged(tmp_path: Path) -> None:
    run = full_run(tmp_path / "output")
    script = json.loads((run / rs.SCRIPT).read_text())
    script["scenes"][0]["text"] = "Texte corrigé."
    (run / rs.SCRIPT).write_text(json.dumps(script))
    assert build_detail(run, Settings()).factcheck.outdated  # type: ignore[union-attr]


def test_assembly_outdated_follows_the_edit_choices(tmp_path: Path) -> None:
    """#230: a choice changed after the assembly says « Réassembler » from the server; before it, nothing is claimed."""
    from video_pipeline.core.assembly_options import AssemblyOptions
    from video_pipeline.workflow.fingerprints import edit_fingerprint

    run = full_run(tmp_path / "output")
    settings = Settings()
    assert build_detail(run, settings).assembly_outdated is False
    state = rs.RunState.load(run)
    state.edit_fingerprint = edit_fingerprint(run, settings)
    state.save(run)
    assert build_detail(run, settings).assembly_outdated is False, "assembled with the current choices"
    options = AssemblyOptions.load(run)
    options.flash_scenes = [1]
    options.save(run)
    assert build_detail(run, settings).assembly_outdated is True
    options.flash_scenes = []
    options.save(run)
    assert build_detail(run, settings).assembly_outdated is False, "going back to the same choices is not outdated"


def test_run_api_and_media_with_range(client: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, tmp_path = client
    workdir = tmp_path / "w"
    run = full_run(workdir / "output")
    http.put("/api/app/workdir", json={"path": str(workdir)})

    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["id"] == run.name and len(detail["scenes"]) == 3
    assert http.get("/api/runs/nope").status_code == 404

    voice = detail["voice"]
    url = f"/api/runs/{run.name}/files/{voice['path']}"
    whole = http.get(url)
    assert whole.status_code == 200 and len(whole.content) == 100 and whole.headers["cache-control"] == "no-store"
    part = http.get(f"{url}?v={voice['version']}", headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == b"0123456789"
    assert part.headers["content-range"] == "bytes 10-19/100" and "immutable" in part.headers["cache-control"]
    assert http.get(f"/api/runs/{run.name}/files/../{run.name}/voice.mp3").status_code in (200, 404)
    assert http.get(f"/api/runs/{run.name}/files/%2E%2E/%2E%2E/w/.env").status_code == 404


def test_live_refresh_when_a_task_changes_the_run(tmp_path: Path) -> None:
    run = full_run(tmp_path / "output")

    async def scenario() -> list[str]:
        stop = asyncio.Event()
        messages: list[str] = []
        stream = watch_run(run, stop, heartbeat=0.2)
        messages.append(await stream.__anext__())
        await asyncio.sleep(0.3)
        (run / rs.FINAL).write_bytes(b"a new final video, longer")
        for _ in range(30):
            message = await asyncio.wait_for(stream.__anext__(), 5)
            messages.append(message)
            if message.startswith("event: changed"):
                break
        stop.set()
        await stream.aclose()
        return messages

    messages = asyncio.run(scenario())
    assert messages[0].startswith("event: ready") and messages[-1].startswith("event: changed")


@pytest.mark.parametrize("name", ["..", "a/b", "", "x;y"])
def test_run_names_are_plain_folder_names(name: str) -> None:
    from video_pipeline.app.runs import valid_run_name

    assert not valid_run_name(name)


def test_run_detail_reports_captions_read_too_fast(tmp_path: Path) -> None:
    """#106: the Voix and Montage stages list the caption groups that stay on screen too briefly."""
    from video_pipeline.app.run_detail import build_detail
    from video_pipeline.core.config import Settings

    run = full_run(tmp_path / "output")
    timeline = json.loads((run / rs.TIMELINE).read_text(encoding="utf-8"))
    scene = timeline["scenes"][1]  # the first scene shows its whole sentence for its whole length (#191)
    start = scene["start"]
    scene["words"] = [
        {"text": "Constantinople", "start": start, "end": start + 0.2},
        {"text": "abdique.", "start": start + 0.2, "end": start + 0.4},
    ]
    (run / rs.TIMELINE).write_text(json.dumps(timeline), encoding="utf-8")
    detail = build_detail(run, Settings())
    assert any("scène 2" in line and "CONSTANTINOPLE" in line for line in detail.reading_warnings)
