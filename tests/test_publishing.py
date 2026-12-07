from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.pipeline import Pipeline
from video_pipeline.publishing import PostContent, instagram, tiktok
from video_pipeline.publishing.instagram import InstagramPublisher
from video_pipeline.publishing.tiktok import TikTokPublisher, chunk_plan, code_challenge
from video_pipeline.publishing.youtube import YouTubePublisher

from .conftest import make_tone, requires_ffmpeg


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self.payload = payload
        self.status_code = status

    def json(self) -> dict[str, Any]:
        return self.payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _content(tmp_path: Path, size: int = 1000) -> PostContent:
    video = tmp_path / "final.mp4"
    video.write_bytes(b"\0" * size)
    return PostContent(
        video_path=video,
        title="Le roi qui a renoncé au trône",
        description="Il a tout lâché.",
        hashtags=["histoire", "#royauté", "fait insolite"],
        credits=["Jean Dupont, CC BY-SA 4.0 — https://commons/1"],
        duration=50.0,
    )


def test_caption_has_hashtags_and_credits(tmp_path: Path) -> None:
    caption = _content(tmp_path).caption
    assert caption == (
        "Il a tout lâché.\n\n#histoire #royauté #faitinsolite\n\nImages : Jean Dupont, CC BY-SA 4.0 — https://commons/1"
    )


@requires_ffmpeg
def test_content_from_run_keeps_only_attribution_credits(tmp_path: Path) -> None:
    script = {"title": "T", "description": "D", "hashtags": ["h"], "scenes": []}
    (tmp_path / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    (tmp_path / "credits.txt").write_text(
        "Scène 0 : A, CC BY 4.0 — u1\nScène 1 : B, Pixabay Content License — u2\nScène 2 : C, Public domain — u3\n",
        encoding="utf-8",
    )
    make_tone(tmp_path / rs.FINAL, 1.0)
    content = PostContent.from_run(tmp_path)
    assert content.credits == ["A, CC BY 4.0 — u1"]


def test_tiktok_chunk_rules_and_pkce() -> None:
    assert chunk_plan(30 * 1024 * 1024) == (30 * 1024 * 1024, 1)
    size = 70 * 1024 * 1024
    chunk, count = chunk_plan(size)
    assert chunk == 10 * 1024 * 1024 and count == 7
    assert code_challenge("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_tiktok_upload_sends_a_draft(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    settings.publish.secrets_dir = str(tmp_path / "secrets")
    publisher = TikTokPublisher(settings)
    publisher.token_path.parent.mkdir()
    publisher.token_path.write_text(json.dumps({"access_token": "tok", "expires_at": time.time() + 3600}))
    calls: list[tuple[str, Any]] = []

    def fake_post(url: str, **kwargs: Any) -> FakeResponse:
        calls.append((url, kwargs.get("json")))
        if url == tiktok.INIT_URL:
            return FakeResponse({"data": {"publish_id": "p1", "upload_url": "https://up"}, "error": {"code": "ok"}})
        return FakeResponse({"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}})

    def fake_put(url: str, **kwargs: Any) -> FakeResponse:
        calls.append((url, kwargs["headers"]["Content-Range"]))
        return FakeResponse({})

    monkeypatch.setattr(tiktok.requests, "post", fake_post)
    monkeypatch.setattr(tiktok.requests, "put", fake_put)
    result = publisher.publish(_content(tmp_path))
    assert result == {"id": "p1", "status": "SEND_TO_USER_INBOX"}
    assert calls[0][1]["source_info"] == {
        "source": "FILE_UPLOAD",
        "video_size": 1000,
        "chunk_size": 1000,
        "total_chunk_count": 1,
    }
    assert calls[1] == ("https://up", "bytes 0-999/1000")


def test_instagram_resumable_reel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    settings.instagram_user_id, settings.instagram_access_token = "42", "tok"
    statuses = iter(["IN_PROGRESS", "FINISHED"])
    seen: list[str] = []

    def fake_post(url: str, **kwargs: Any) -> FakeResponse:
        seen.append(url)
        if url.endswith("/42/media"):
            assert kwargs["data"]["media_type"] == "REELS"
            assert kwargs["data"]["upload_type"] == "resumable"
            return FakeResponse({"id": "c1"})
        if "rupload" in url:
            assert kwargs["headers"]["file_size"] == "1000"
            return FakeResponse({"success": True})
        return FakeResponse({"id": "m1"})

    def fake_get(url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith("/c1"):
            return FakeResponse({"status_code": next(statuses)})
        return FakeResponse({"permalink": "https://instagram.com/reel/x"})

    monkeypatch.setattr(instagram.requests, "post", fake_post)
    monkeypatch.setattr(instagram.requests, "get", fake_get)
    monkeypatch.setattr(instagram.time, "sleep", lambda _: None)
    result = InstagramPublisher(settings).publish(_content(tmp_path))
    assert result == {"id": "m1", "url": "https://instagram.com/reel/x"}
    assert seen[-1].endswith("/42/media_publish")


def test_youtube_body(tmp_path: Path) -> None:
    body = YouTubePublisher(Settings()).body(_content(tmp_path))
    assert body["status"] == {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": True,
    }
    assert body["snippet"]["categoryId"] == "27"
    assert "#histoire" in body["snippet"]["description"]


class FakePublisher:
    def __init__(self, name: str, fail: bool = False) -> None:
        self.name = name
        self.fail = fail

    def publish(self, content: PostContent) -> dict[str, str]:
        if self.fail:
            raise ConnectionError("boom")
        return {"id": f"{self.name}-1", "url": f"https://{self.name}/1"}


@requires_ffmpeg
def test_publish_needs_confirmation_and_never_posts_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    state = rs.RunState(topic="t")
    (run_dir / rs.SCRIPT).write_text(json.dumps({"title": "T", "description": "D", "hashtags": [], "scenes": []}))
    make_tone(run_dir / rs.FINAL, 1.0)
    pipe = Pipeline(Settings())

    state.save(run_dir)
    with pytest.raises(RuntimeError, match="assemble"):
        pipe.publish(run_dir, ["youtube"], lambda *_: True)

    state.mark("assemble", "done")
    state.save(run_dir)
    publishers = {"youtube": FakePublisher("youtube"), "tiktok": FakePublisher("tiktok", fail=True)}
    monkeypatch.setattr("video_pipeline.publishing.get_publisher", lambda name, settings: publishers[name])

    assert pipe.publish(run_dir, ["youtube"], lambda *_: False) == {}
    assert rs.RunState.load(run_dir).published == {}

    with pytest.raises(RuntimeError, match="tiktok"):
        pipe.publish(run_dir, ["youtube", "tiktok"], lambda *_: True)
    assert list(rs.RunState.load(run_dir).published) == ["youtube"]

    asked: list[list[str]] = []
    publishers["tiktok"].fail = False
    pipe.publish(run_dir, ["youtube", "tiktok"], lambda _, platforms: asked.append(platforms) or True)
    assert asked == [["tiktok"]]
    assert "publié    tiktok" in pipe.status(run_dir)
