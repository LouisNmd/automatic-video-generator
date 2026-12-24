"""Assisted publication (#121, #102, #118, #119): the kit, the marks, the helper routes and the cover."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.cover_data import Choices
from video_pipeline.core.run_lock import run_lock
from video_pipeline.engines.publishing import PostContent
from video_pipeline.engines.publishing.cover import COVER, COVER_CHOICE, default_cover
from video_pipeline.engines.publishing.kit import (
    INSTAGRAM_CAPTION_LIMIT,
    TIKTOK_CAPTION_LIMIT,
    YOUTUBE_TITLE_LIMIT,
    build_kit,
    check_link,
    utf16_length,
)
from video_pipeline.engines.publishing.marks import mark_published, unmark_published
from video_pipeline.workflow.thumbnail import create

from .conftest import make_tone, requires_ffmpeg
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

App = tuple[TestClient, AppContext, Path]


def _content(tmp_path: Path, **kw: Any) -> PostContent:
    values: dict[str, Any] = {
        "video_path": tmp_path / "final.mp4",
        "title": "Le roi qui a renoncé",
        "description": "Il a tout lâché.",
        "hashtags": ["histoire", "#roi"],
        "ai_images": True,
    }
    values.update(kw)
    return PostContent(**values)


def assembled(workdir: Path) -> Path:
    run = full_run(workdir / "output")
    state = rs.RunState.load(run)
    state.mark("assemble", "done", detail="6.0s")
    state.save(run)
    make_tone(run / rs.FINAL, 1.0)
    return run


def test_kit_texts_per_platform_and_shorts_tag(tmp_path: Path) -> None:
    youtube = build_kit(_content(tmp_path), "youtube")
    assert [t.id for t in youtube.texts] == ["title", "description"]
    assert youtube.texts[0].text == "Le roi qui a renoncé" and youtube.texts[0].limit == YOUTUBE_TITLE_LIMIT
    assert "#shorts" in youtube.texts[1].text and "#histoire" in youtube.texts[1].text
    assert not youtube.warnings
    assert any("pas conçu pour les enfants" in r.text for r in youtube.reminders)
    assert any("IA" in r.text for r in youtube.reminders)
    tiktok = build_kit(_content(tmp_path), "tiktok")
    assert "#shorts" not in tiktok.texts[0].text
    assert build_kit(_content(tmp_path, hashtags=["Shorts"]), "youtube").texts[1].text.count("#shorts") == 1


def test_kit_length_warnings_never_block(tmp_path: Path) -> None:
    long_title = build_kit(_content(tmp_path, title="x" * (YOUTUBE_TITLE_LIMIT + 1)), "youtube")
    assert long_title.warnings and "100" in long_title.warnings[0]
    long_caption = build_kit(_content(tmp_path, description="y" * INSTAGRAM_CAPTION_LIMIT), "instagram")
    assert any("limite est 2200" in w for w in long_caption.warnings)
    many_tags = build_kit(_content(tmp_path, hashtags=[f"t{i}" for i in range(31)]), "instagram")
    assert any("30" in w for w in many_tags.warnings)
    emoji = _content(tmp_path, description="😀" * (TIKTOK_CAPTION_LIMIT // 2))
    assert utf16_length("😀") == 2
    assert build_kit(emoji, "tiktok").warnings, "UTF-16 units: an emoji counts twice"
    with pytest.raises(ValueError):
        build_kit(_content(tmp_path), "facebook")


def test_link_checked_per_domain() -> None:
    assert check_link("youtube", " https://youtu.be/abc ") == "https://youtu.be/abc"
    assert check_link("youtube", "https://www.youtube.com/shorts/abc")
    assert check_link("tiktok", "https://www.tiktok.com/@a/video/1")
    assert check_link("instagram", "https://www.instagram.com/reel/x/")
    for platform, bad in [
        ("youtube", "http://youtu.be/abc"),
        ("youtube", "https://tiktok.com/x"),
        ("tiktok", "https://evil.example/?u=tiktok.com"),
        ("instagram", "https://instagram.com.evil.example/x"),
        ("instagram", "javascript:alert(1)"),
        ("youtube", "https://user:pw@youtube.com/x"),
    ]:
        with pytest.raises(ValueError, match="https://"):
            check_link(platform, bad)


def test_kit_route_and_marks(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = assembled(workdir)
    kit = http.get(f"/api/runs/{run.name}/publish").json()
    assert kit["ready"] and [p["platform"] for p in kit["platforms"]] == ["youtube", "tiktok", "instagram"]
    assert all(p["published"] is None for p in kit["platforms"])
    state = rs.RunState.load(run)
    assert state.published == {}

    marked = http.post(f"/api/runs/{run.name}/published/youtube", json={"url": "https://youtu.be/x"}).json()
    youtube = marked["platforms"][0]["published"]
    assert youtube["url"] == "https://youtu.be/x" and youtube["method"] == "manual"
    assert rs.RunState.load(run).published["youtube"].method == "manual"
    assert http.post(f"/api/runs/{run.name}/published/tiktok", json={}).status_code == 200, "the link is optional"
    bad = http.post(f"/api/runs/{run.name}/published/instagram", json={"url": "https://youtu.be/x"})
    assert bad.status_code == 422 and "Instagram" in bad.json()["detail"]
    assert "instagram" not in rs.RunState.load(run).published

    with run_lock(run, "other"):
        assert http.post(f"/api/runs/{run.name}/published/instagram", json={}).status_code == 409
    after = http.delete(f"/api/runs/{run.name}/published/youtube").json()
    assert after["platforms"][0]["published"] is None and "youtube" not in rs.RunState.load(run).published


def test_publish_stage_follows_the_marks(app: App) -> None:  # noqa: F811
    from video_pipeline.core.config import Settings
    from video_pipeline.workflow.validation import stage_states

    _, _, workdir = app
    run = assembled(workdir)

    def status() -> str:
        return next(s.status for s in stage_states(run, Settings()) if s.stage == "publish")

    assert status() != "validated"
    mark_published(run, "tiktok", "")
    assert status() == "validated"
    unmark_published(run, "tiktok")
    assert status() != "validated"


def test_not_assembled_run_has_no_kit(app: App) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    kit = http.get(f"/api/runs/{run.name}/publish").json()
    assert not kit["ready"] and kit["platforms"] == [] and kit["blocker"]


def test_open_url_whitelist(app: App, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    http, _, workdir = app
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    run = assembled(workdir)
    assert http.post("/api/open-url", json={"url": "https://studio.youtube.com"}).status_code == 200
    assert http.post("/api/open-url", json={"url": "https://www.tiktok.com/tiktokstudio/upload"}).status_code == 200
    assert http.post("/api/open-url", json={"url": "https://evil.example"}).status_code == 422
    assert http.post("/api/open-url", json={"url": "https://youtu.be/x", "run": run.name}).status_code == 422
    http.post(f"/api/runs/{run.name}/published/youtube", json={"url": "https://youtu.be/x"})
    assert http.post("/api/open-url", json={"url": "https://youtu.be/x", "run": run.name}).status_code == 200
    assert opened == ["https://studio.youtube.com", "https://www.tiktok.com/tiktokstudio/upload", "https://youtu.be/x"]
    assert http.post("/api/open-url", json={"url": "file:///etc/passwd"}).status_code == 422


def test_reveal_only_files_of_the_run(app: App, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    http, _, workdir = app
    run = assembled(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(list(cmd)))
    assert http.post(f"/api/runs/{run.name}/reveal", json={"file": "final"}).json()["done"] is True
    assert calls == [["open", "-R", str((run / rs.FINAL).resolve())]]
    assert http.post(f"/api/runs/{run.name}/reveal", json={"file": "cover"}).status_code == 404, "not exported yet"
    assert http.post(f"/api/runs/{run.name}/reveal", json={"file": "../x"}).status_code == 422
    outside = workdir / "secret.mp4"
    outside.write_bytes(b"s")
    (run / rs.FINAL).unlink()
    (run / rs.FINAL).symlink_to(outside)
    assert http.post(f"/api/runs/{run.name}/reveal", json={"file": "final"}).status_code == 404, "symlink escapes"


def test_clipboard_uses_stdin_and_never_logs(app: App, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:  # noqa: F811
    http, _, _ = app
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        if cmd == ["pbpaste"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=seen["input"])
        seen.update(cmd=cmd, input=kw.get("input"))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake_run)
    secret_text = "Titre très secret"
    assert http.post("/api/clipboard", json={"text": secret_text}).json()["done"] is True
    assert seen["cmd"] == ["pbcopy"] and seen["input"] == secret_text.encode()
    assert secret_text not in " ".join(seen["cmd"])
    assert secret_text not in capsys.readouterr().err
    monkeypatch.setattr(sys, "platform", "linux")
    other = http.post("/api/clipboard", json={"text": "x"}).json()
    assert other["done"] is False and other["detail"]


def test_no_upload_api_left() -> None:
    from video_pipeline.app.cli import build_parser
    from video_pipeline.app.server import create_app  # noqa: F401

    parser = build_parser()
    for command in ("publish", "auth"):
        with pytest.raises(SystemExit):
            parser.parse_args([command])


def test_default_cover_prefers_a_character_closeup(app: App) -> None:  # noqa: F811
    _, _, workdir = app
    run = full_run(workdir / "output")
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    for scene in script["scenes"]:
        scene["shot"] = {"frame": "wide shot of the hall", "characters": []}
    assert default_cover(run, script) == 0, "no close-up: the hook"
    script["scenes"][1]["shot"] = {"frame": "close-up of the king's face", "characters": ["roi"]}
    (run / "visuals" / "scene_01.png").write_bytes(b"x")
    assert default_cover(run, script) == 0 or default_cover(run, script) == 1
    (run / "visuals" / "scene_00.png").unlink()
    assert default_cover(run, script) == 1
    script["scenes"][1]["shot"] = {"frame": "close-up of a crown", "characters": []}
    assert default_cover(run, script) == 1, "no character: the first key frame (the hook is missing here)"


@requires_ffmpeg
def test_cover_export_is_1080x1920(app: App) -> None:  # noqa: F811
    from video_pipeline.engines.images.visuals.images import image_size

    http, _, workdir = app
    run = assembled(workdir)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=1280x720",
            "-frames:v",
            "1",
            str(run / "visuals" / "scene_00.png"),
        ],
        check=True,
    )
    script = json.loads((run / "script.json").read_text(encoding="utf-8"))
    create(run, script, Choices(scene=0))
    assert image_size(run / COVER) == (1080, 1920)
    # The background is there: the route lays the title at once, without a task.
    result = http.put(f"/api/runs/{run.name}/cover", json={"scene": 0, "text": "Un mot"}).json()
    assert result["job"] is None and result["kit"]["cover"]["up_to_date"]
    assert result["kit"]["cover"]["exported"]["path"] == COVER
    assert json.loads((run / COVER_CHOICE).read_text())["text"] == "Un mot"
    assert http.put(f"/api/runs/{run.name}/cover", json={"scene": 5}).status_code == 422


def test_script_and_themes_do_not_target_young_children() -> None:
    """#119: the video is declared « not made for kids » on YouTube, so nothing must aim at young children."""
    from video_pipeline.engines.themes.theme_suggester import ThemeSuggester

    assert "jeunes enfants" in ThemeSuggester._system_prompt()
    assert "jeunes enfants" in Path("prompts/script_system.txt").read_text(encoding="utf-8")


def test_openapi_has_no_account_nor_upload_route() -> None:
    from video_pipeline.app.openapi import schema

    paths: Any = schema()["paths"]
    assert not [p for p in paths if p.startswith("/api/accounts")]
    assert "post" not in paths["/api/runs/{run}/publish"], "reading the kit only: nothing is ever uploaded"
