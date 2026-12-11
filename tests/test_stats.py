"""Read-only statistics by API (ticket #103): matching, tokens, missing metrics, stats.json. No network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests

from video_pipeline.run_state import Publication, RunState
from video_pipeline.stats import google_auth, match, service
from video_pipeline.stats.instagram import InstagramStats
from video_pipeline.stats.models import Candidate, PlatformStats, RunStats
from video_pipeline.stats.youtube import YouTubeStats, video_id_from_url

NOW = datetime(2026, 12, 14, 10, 0).astimezone()
CLIENT = json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}})
TOKEN = json.dumps({"refresh_token": "rt"})


class FakeReply:
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> dict[str, Any]:
        return self._body


class FakeSession(requests.Session):
    """Answers by the end of the URL; remembers every call (to prove nothing else was asked)."""

    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__()
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _answer(self, url: str, params: dict[str, Any]) -> FakeReply:
        self.calls.append((url, params))
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                chosen = answer(params) if callable(answer) else answer
                return chosen if isinstance(chosen, FakeReply) else FakeReply(200, chosen)
        return FakeReply(404, {})

    def get(self, url: str, **kwargs: Any) -> FakeReply:  # type: ignore[override]
        return self._answer(url, kwargs.get("params") or {})

    def post(self, url: str, **kwargs: Any) -> FakeReply:  # type: ignore[override]
        return self._answer(url, kwargs.get("data") or {})


class Vault:
    def __init__(self, **values: str) -> None:
        self.values = values

    def get(self, name: str) -> str:
        return self.values.get(name, "")


def _run(tmp_path: Path, **published: str) -> Path:
    state = RunState(topic="Le roi", created_at=(NOW - timedelta(days=2)).isoformat())
    for platform, url in published.items():
        state.published[platform] = Publication(
            platform=platform, url=url, at=(NOW - timedelta(days=1)).isoformat(), method="manual"
        )
    state.save(tmp_path)
    (tmp_path / "script.json").write_text(
        json.dumps({"title": "Il a arnaqué le mauvais cow-boy 🤠", "description": "Une histoire vraie du Far West."}),
        encoding="utf-8",
    )
    return tmp_path


YT_ROWS = {
    "columnHeaders": [{"name": "views"}, {"name": "averageViewDuration"}, {"name": "likes"}],
    "rows": [[1200, 14.5, 80]],
}


def _youtube_session(videos: list[tuple[str, str, str]], analytics: Any = None) -> FakeSession:
    return FakeSession(
        {
            "/token": {"access_token": "at"},
            "/channels": {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UP"}}}]},
            "/playlistItems": {
                "items": [
                    {"snippet": {"title": t}, "contentDetails": {"videoId": i, "videoPublishedAt": at}}
                    for i, t, at in videos
                ]
            },
            "/reports": analytics if analytics is not None else YT_ROWS,
        }
    )


def _when(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


# ------------------------------------------------------------------ matching


def test_a_video_id_is_read_from_every_kind_of_youtube_link() -> None:
    for url in (
        "https://www.youtube.com/shorts/abcdefghijk",
        "https://youtu.be/abcdefghijk?si=x",
        "https://www.youtube.com/watch?v=abcdefghijk&t=3",
    ):
        assert video_id_from_url(url) == "abcdefghijk", url
    assert video_id_from_url("https://example.com/watch?v=abcdefghijk") == ""
    assert video_id_from_url("") == ""


def test_matching_by_the_link_recorded_with_the_mark(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="https://www.youtube.com/shorts/abcdefghijk")
    session = _youtube_session([])
    stats = service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), session, now=NOW)
    entry = stats.platforms["youtube"]
    assert entry.status == "ok" and entry.video_id == "abcdefghijk"
    assert not any(url.endswith("/playlistItems") for url, _ in session.calls), "no search: the link is enough"
    assert entry.metrics["views"] == 1200 and entry.metrics["averageViewDuration"] == 14.5
    assert entry.metrics["shares"] is None, "a metric the API did not give is unavailable, not an error"
    reports = [p for u, p in session.calls if u.endswith("/reports")]
    assert {p["filters"] for p in reports} == {"video==abcdefghijk"}
    assert [p["metrics"] for p in reports].count("audienceWatchRatio") == 1, "the single retention try (#104)"
    assert len(reports) == 2


def test_matching_by_title_among_recent_videos(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="")
    session = _youtube_session(
        [
            ("vid00000001", "Autre sujet sans rapport", _when(1)),
            ("vid00000002", "Il a arnaqué le mauvais cow-boy #shorts", _when(1)),
        ]
    )
    stats = service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), session, now=NOW)
    assert stats.platforms["youtube"].video_id == "vid00000002"
    assert stats.platforms["youtube"].status == "ok"


def test_an_ambiguous_case_offers_a_list_and_the_choice_is_remembered(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="")
    videos = [
        ("vid00000001", "Il a arnaqué le mauvais cow-boy", _when(1)),
        ("vid00000002", "Il a arnaqué le mauvais cow-boy (version 2)", _when(1)),
    ]
    vault = Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN)
    stats = service.refresh(run, vault, _youtube_session(videos), now=NOW)
    entry = stats.platforms["youtube"]
    assert entry.status == "ambiguous" and {c.id for c in entry.candidates} == {"vid00000001", "vid00000002"}
    with pytest.raises(ValueError):
        service.choose_video(run, "youtube", "inconnue")
    service.choose_video(run, "youtube", "vid00000002")
    session = _youtube_session(videos)
    again = service.refresh(run, vault, session, now=NOW).platforms["youtube"]
    assert again.status == "ok" and again.video_id == "vid00000002" and again.chosen
    assert not any(url.endswith("/playlistItems") for url, _ in session.calls)


def test_no_recent_video_is_not_found(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="")
    stats = service.refresh(
        run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), _youtube_session([]), now=NOW
    )
    assert stats.platforms["youtube"].status == "not_found"


def test_a_video_published_before_the_run_is_never_chosen() -> None:
    old = Candidate(id="a", title="Il a arnaqué le mauvais cow-boy", published_at=_when(30))
    found, listed = match.pick([old], ["Il a arnaqué le mauvais cow-boy"], NOW - timedelta(days=2), NOW)
    assert (found is None and listed == [old]) or found is None


# ------------------------------------------------------------------ tokens and connections


def test_not_connected_is_a_status_and_calls_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="https://youtu.be/abcdefghijk")
    session = _youtube_session([])
    stats = service.refresh(run, Vault(), session, now=NOW)
    assert stats.platforms["youtube"].status == "disconnected" and session.calls == []


def test_an_expired_token_is_a_status_with_a_message_not_an_error(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="https://youtu.be/abcdefghijk")
    session = FakeSession({"/token": FakeReply(400, {"error": "invalid_grant"})})
    stats = service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), session, now=NOW)
    entry = stats.platforms["youtube"]
    assert entry.status == "expired" and "7 jours" in entry.message


def test_a_network_failure_is_a_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(tmp_path, youtube="https://youtu.be/abcdefghijk")

    class Down(FakeSession):
        def post(self, url: str, **kwargs: Any) -> FakeReply:  # type: ignore[override]
            raise requests.ConnectionError("off")

    stats = service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), Down({}), now=NOW)
    assert stats.platforms["youtube"].status == "error"


def test_a_metric_refused_by_the_api_is_asked_again_alone_then_unavailable() -> None:
    def analytics(params: dict[str, Any]) -> FakeReply:
        if "," in params["metrics"]:
            return FakeReply(400, {})
        if params["metrics"] == "views":
            return FakeReply(200, {"columnHeaders": [{"name": "views"}], "rows": [[7]]})
        return FakeReply(400, {})

    values = YouTubeStats(FakeSession({"/reports": analytics}), "at").metrics("vid", "2026-12-01", "2026-12-14")
    assert values["views"] == 7
    assert [v for k, v in values.items() if k != "views"] == [None] * 6


def test_a_video_without_a_row_yet_gives_unavailable_metrics() -> None:
    values = YouTubeStats(FakeSession({"/reports": {"columnHeaders": [], "rows": []}}), "at").metrics(
        "vid", "2026-12-01", "2026-12-14"
    )
    assert set(values.values()) == {None}


def test_google_client_file_and_flow() -> None:
    client = google_auth.parse_client(CLIENT)
    assert client.client_id == "cid"
    for bad in ("pas du json", json.dumps({"web": {"client_id": "x"}}), json.dumps({"installed": {}})):
        with pytest.raises(ValueError):
            google_auth.parse_client(bad)
    flow = google_auth.new_flow(client, 5050)
    assert "code_challenge_method=S256" in flow.url and "127.0.0.1%3A5050" in flow.url
    assert "yt-analytics.readonly" in flow.url and flow.state in flow.url
    token = google_auth.exchange_code(
        FakeSession({"/token": {"refresh_token": "r", "access_token": "a"}}), client, flow, "code"
    )
    assert token == "r"


def test_the_redirect_listener_receives_the_code() -> None:
    import threading
    import urllib.request

    redirect = google_auth.Redirect()
    result: dict[str, str] = {}
    thread = threading.Thread(target=lambda: result.update(redirect.wait(10)))
    thread.start()
    urllib.request.urlopen(f"http://127.0.0.1:{redirect.port}/?code=abc&state=xyz", timeout=5).read()
    thread.join(10)
    assert result == {"code": "abc", "state": "xyz"}


# ------------------------------------------------------------------ Instagram


def _instagram_session(account: str = "MEDIA_CREATOR", media: Any = None, insights: Any = None) -> FakeSession:
    return FakeSession(
        {
            "/me": {"account_type": account},
            "/me/media": media
            if media is not None
            else {
                "data": [
                    {
                        "id": "m1",
                        "caption": "Il a arnaqué le mauvais cow-boy\n#histoire",
                        "timestamp": _when(1),
                        "permalink": "https://www.instagram.com/reel/ABC123/",
                        "media_product_type": "REELS",
                    },
                    {"id": "m2", "caption": "photo", "timestamp": _when(1), "media_product_type": "FEED"},
                ]
            },
            "/insights": insights
            if insights is not None
            else {
                "data": [
                    {"name": "views", "values": [{"value": 900}]},
                    {"name": "reach", "total_value": {"value": 700}},
                    {"name": "ig_reels_avg_watch_time", "values": [{"value": 12000}]},
                ]
            },
        }
    )


def test_instagram_by_the_recorded_link(tmp_path: Path) -> None:
    run = _run(tmp_path, instagram="https://www.instagram.com/reel/ABC123/")
    stats = service.refresh(run, Vault(INSTAGRAM_ACCESS_TOKEN="tok"), _instagram_session(), now=NOW)
    entry = stats.platforms["instagram"]
    assert entry.status == "ok" and entry.video_id == "m1"
    assert entry.metrics["views"] == 900 and entry.metrics["reach"] == 700
    assert entry.metrics["reels_skip_rate"] is None, "in development at Meta: unavailable, never an error"


def test_instagram_by_the_caption_when_there_is_no_link(tmp_path: Path) -> None:
    run = _run(tmp_path, instagram="")
    stats = service.refresh(run, Vault(INSTAGRAM_ACCESS_TOKEN="tok"), _instagram_session(), now=NOW)
    assert stats.platforms["instagram"].video_id == "m1"


def test_a_personal_instagram_account_says_it_needs_a_professional_one(tmp_path: Path) -> None:
    run = _run(tmp_path, instagram="")
    session = _instagram_session(account="PERSONAL")
    entry = service.refresh(run, Vault(INSTAGRAM_ACCESS_TOKEN="tok"), session, now=NOW).platforms["instagram"]
    assert entry.status == "pro_required" and "compte professionnel" in entry.message
    assert not any("/insights" in url for url, _ in session.calls)


def test_instagram_without_a_token_is_disconnected(tmp_path: Path) -> None:
    run = _run(tmp_path, instagram="")
    assert service.refresh(run, Vault(), _instagram_session(), now=NOW).platforms["instagram"].status == "disconnected"


def test_instagram_insights_are_asked_again_one_by_one_when_refused() -> None:
    def insights(params: dict[str, Any]) -> FakeReply:
        if params["metric"] == "likes":
            return FakeReply(200, {"data": [{"name": "likes", "values": [{"value": 5}]}]})
        return FakeReply(400, {"error": {}})

    values = InstagramStats(FakeSession({"/insights": insights}), "t").metrics("m1")
    assert values["likes"] == 5 and values["views"] is None


# ------------------------------------------------------------------ stats.json and calls


def test_stats_json_is_written_with_the_date_and_no_absolute_path(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="https://youtu.be/abcdefghijk")
    service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), _youtube_session([]), now=NOW)
    text = (run / "stats.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    saved = RunStats.load(run).platforms["youtube"]
    assert saved.fetched_at == NOW.isoformat(timespec="seconds")


def test_a_platform_not_marked_as_published_is_never_read(tmp_path: Path) -> None:
    run = _run(tmp_path)
    session = _youtube_session([])
    assert (
        service.refresh(run, Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN), session, now=NOW).platforms
        == {}
    )
    assert session.calls == []


def test_opening_the_page_does_not_read_again_a_fresh_reading_but_the_button_does(tmp_path: Path) -> None:
    run = _run(tmp_path, youtube="https://youtu.be/abcdefghijk")
    vault = Vault(YOUTUBE_STATS_CLIENT=CLIENT, YOUTUBE_STATS_TOKEN=TOKEN)
    service.refresh(run, vault, _youtube_session([]), now=NOW)
    quiet = _youtube_session([])
    service.refresh(run, vault, quiet, force=False, now=NOW + timedelta(minutes=5))
    assert quiet.calls == []
    service.refresh(run, vault, quiet, force=False, now=NOW + timedelta(minutes=30))
    assert quiet.calls
    loud = _youtube_session([])
    service.refresh(run, vault, loud, force=True, now=NOW + timedelta(minutes=31))
    assert loud.calls


def test_a_broken_stats_file_is_read_as_nothing(tmp_path: Path) -> None:
    (tmp_path / "stats.json").write_text("{pas du json", encoding="utf-8")
    assert RunStats.load(tmp_path).platforms == {}
    assert PlatformStats().status == "not_fetched"
