"""The statistics in the app (ticket #103): connections in the keychain, readings, no network but on request."""

from __future__ import annotations

import json
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app import stats_api
from video_pipeline.app.server import AppContext
from video_pipeline.run_state import Publication, RunState
from video_pipeline.stats.models import PlatformStats, RunStats

from .test_app_api import MemoryKeyring, client, keychain, make_run, support  # noqa: F401
from .test_stats import CLIENT, TOKEN, FakeSession, _youtube_session

Env = tuple[TestClient, AppContext, Path]


def _workdir(env: Env) -> Path:
    http, _, tmp = env
    work = tmp / "work"
    (work / "output").mkdir(parents=True)
    assert http.put("/api/app/workdir", json={"path": str(work)}).status_code == 200
    return work / "output"


def _published(output: Path, name: str = "20261201_roi", **links: str) -> Path:
    run = make_run(output, name)
    state = RunState.load(run)
    now = datetime.now().astimezone()
    state.created_at = (now - timedelta(days=2)).isoformat()
    for platform, url in links.items():
        state.published[platform] = Publication(platform=platform, url=url, at=now.isoformat(), method="manual")
    state.save(run)
    return run


def _fake_network(monkeypatch: pytest.MonkeyPatch, session: FakeSession) -> None:
    monkeypatch.setattr("video_pipeline.app.stats_api.requests.Session", lambda: session)


@pytest.fixture
def env(client: Env) -> Env:  # noqa: F811
    return client


def test_the_credentials_go_to_the_keychain_and_never_come_back(env: Env, keychain: MemoryKeyring) -> None:  # noqa: F811
    http, _, _ = env
    assert http.get("/api/stats/connections").json()["youtube"]["state"] == "unset"
    assert http.put("/api/stats/youtube/client", json={"content": "pas du json"}).status_code == 422
    assert http.put("/api/stats/youtube/client", json={"content": json.dumps({"web": {}})}).status_code == 422
    ready = http.put("/api/stats/youtube/client", json={"content": CLIENT})
    assert ready.status_code == 200 and ready.json()["youtube"]["state"] == "ready"
    assert "cid" not in ready.text and "sec" not in ready.text
    assert http.put("/api/stats/instagram/token", json={"value": "  "}).status_code == 422
    done = http.put("/api/stats/instagram/token", json={"value": "tok-secret"})
    assert done.json()["instagram"]["state"] == "connected" and "tok-secret" not in done.text
    assert any(v == "tok-secret" for v in keychain.store.values())
    assert "INSTAGRAM_ACCESS_TOKEN" not in {
        k.name for k in __import__("video_pipeline.app.keys", fromlist=["KEYS"]).KEYS
    }
    assert http.delete("/api/stats/instagram").json()["instagram"]["state"] == "unset"
    assert http.delete("/api/stats/youtube").json()["youtube"]["state"] == "unset"


def test_the_stats_credentials_are_not_sent_to_the_worker(env: Env, keychain: MemoryKeyring) -> None:  # noqa: F811
    from video_pipeline.app import keys

    http, _, _ = env
    http.put("/api/stats/instagram/token", json={"value": "tok-secret"})
    assert "tok-secret" not in keys.worker_environment().values()
    assert http.put("/api/keys/INSTAGRAM_ACCESS_TOKEN", json={"value": "x"}).status_code == 404


def test_connecting_youtube_stores_the_token_after_the_browser_comes_back(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    keychain: MemoryKeyring,  # noqa: F811
) -> None:
    http, _, _ = env
    assert http.post("/api/stats/youtube/connect").status_code == 422, "no client file yet"
    http.put("/api/stats/youtube/client", json={"content": CLIENT})
    _fake_network(monkeypatch, FakeSession({"/token": {"refresh_token": "rt-new", "access_token": "a"}}))
    opened: list[str] = []

    def browser(url: str) -> bool:
        opened.append(url)
        query = parse_qs(urlparse(url).query)
        back = f"{query['redirect_uri'][0]}?code=thecode&state={query['state'][0]}"
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=10).read()).start()
        return True

    monkeypatch.setattr("video_pipeline.app.stats_api.webbrowser.open", browser)
    http.post("/api/stats/youtube/connect")
    assert opened and opened[0].startswith("https://accounts.google.com/")
    for _ in range(100):
        if http.get("/api/stats/connections").json()["youtube"]["state"] == "connected":
            break
        threading.Event().wait(0.1)
    assert http.get("/api/stats/connections").json()["youtube"]["state"] == "connected"
    assert any("rt-new" in v for v in keychain.store.values())


def test_a_reading_is_a_file_read_and_the_button_is_the_only_network_use(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, _ = env
    output = _workdir(env)
    _published(output, youtube="https://youtu.be/abcdefghijk")
    http.put("/api/stats/youtube/client", json={"content": CLIENT})
    http.put("/api/stats/instagram/token", json={"value": "x"})
    from video_pipeline.app import keys

    keys.set_key("YOUTUBE_STATS_TOKEN", TOKEN)
    session = _youtube_session([])
    _fake_network(monkeypatch, session)

    first = http.get("/api/runs/20261201_roi/stats").json()
    assert first["measured"] == ["youtube"] and first["platforms"]["youtube"]["status"] == "not_fetched"
    assert http.get("/api/stats/results").status_code == 200
    assert session.calls == [], "reading the files uses no network"

    refreshed = http.post("/api/runs/20261201_roi/stats/refresh", json={}).json()
    youtube = refreshed["platforms"]["youtube"]
    assert youtube["status"] == "ok" and youtube["metrics"]["views"] == 1200
    assert "views" in youtube["shown"] and youtube["label"] == "YouTube Shorts"
    assert RunStats.load(output / "20261201_roi").platforms["youtube"].status == "ok"

    calls = len(session.calls)
    http.post("/api/runs/20261201_roi/stats/refresh", json={"force": False})
    assert len(session.calls) == calls, "the page just opened does not read a fresh reading again"
    http.post("/api/runs/20261201_roi/stats/refresh", json={})
    assert len(session.calls) > calls


def test_the_list_of_results_holds_only_published_and_measured_videos(env: Env) -> None:
    http, _, _ = env
    output = _workdir(env)
    _published(output, "20261201_a", youtube="https://youtu.be/abcdefghijk")
    _published(output, "20261202_b", tiktok="https://www.tiktok.com/@x/video/1")
    make_run(output, "20261203_c")
    listed = http.get("/api/stats/results").json()["runs"]
    assert [r["run"] for r in listed] == ["20261201_a"]
    assert listed[0]["title"] == "Le roi 👑"


def test_choosing_among_candidates_goes_through_the_api(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    http, _, _ = env
    output = _workdir(env)
    run = _published(output, youtube="")
    http.put("/api/stats/youtube/client", json={"content": CLIENT})
    from video_pipeline.app import keys

    keys.set_key("YOUTUBE_STATS_TOKEN", TOKEN)
    when = datetime.now().astimezone().isoformat()
    videos = [("vid00000001", "Un titre", when), ("vid00000002", "Un autre titre", when)]
    _fake_network(monkeypatch, _youtube_session(videos))
    result = http.post("/api/runs/20261201_roi/stats/refresh", json={}).json()["platforms"]["youtube"]
    assert result["status"] == "ambiguous" and len(result["candidates"]) == 2
    assert http.put("/api/runs/20261201_roi/stats/youtube/video", json={"id": "zzz"}).status_code == 422
    chosen = http.put("/api/runs/20261201_roi/stats/youtube/video", json={"id": "vid00000002"})
    assert chosen.status_code == 200
    assert RunStats.load(run).platforms["youtube"].chosen is True


def test_the_page_of_an_unknown_run_is_a_404(env: Env) -> None:
    http, _, _ = env
    _workdir(env)
    assert http.get("/api/runs/inconnu/stats").status_code == 404
    assert PlatformStats().status == "not_fetched" and stats_api.LABELS["youtube"]


def test_the_results_list_groups_videos_by_recorded_variant(env: Env) -> None:
    http, _, _ = env
    output = _workdir(env)
    run = _published(output, "20261201_a", youtube="https://youtu.be/abcdefghijk")
    state = RunState.load(run)
    state.variants = {"title": "yes", "hook": "question"}
    state.save(run)
    _published(output, "20261202_b", youtube="https://youtu.be/bbbbbbbbbbb")  # published, no log
    for name in ("20261201_a", "20261202_b"):
        RunStats(
            platforms={"youtube": PlatformStats(status="ok", metrics={"averageViewDuration": 12.0, "views": 5})}
        ).save(output / name)
    body = http.get("/api/stats/results").json()
    assert body["min_videos"] == 5 and body["unrecorded"] == 1
    title = next(c for c in body["comparisons"] if c["key"] == "title")
    group = title["groups"][0]
    assert group["label"] == "avec titre" and group["videos"] == 1 and group["measured"] == {"youtube": 1}
    assert group["means"] == {}, "one video is not enough to show an average"
    assert any(m["name"] == "reels_skip_rate" for m in body["compared"])


def test_a_new_assembly_records_the_variants_in_the_manifest(tmp_path: Path) -> None:
    from video_pipeline.config import Settings
    from video_pipeline.pipeline import Pipeline
    from video_pipeline.run_state import RunState

    RunState(topic="x").save(tmp_path)
    (tmp_path / "script.json").write_text(json.dumps({"scenes": [{"text": "Combien ? Beaucoup."}]}), encoding="utf-8")
    Pipeline(Settings())._record_variants(tmp_path)
    assert RunState.load(tmp_path).variants["hook"] == "question"
