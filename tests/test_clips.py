from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
import requests

from video_pipeline import run_state as rs
from video_pipeline.assembler import Assembler
from video_pipeline.clips import (
    ClipAPIError,
    ClipGenerator,
    ClipStillRunning,
    SandAPIError,
    SandClient,
    WaveSpeedClient,
    clip_length,
    make_client,
)
from video_pipeline.config import Settings
from video_pipeline.publishing import PostContent
from video_pipeline.script_models import Script
from video_pipeline.utils import probe_duration
from video_pipeline.visuals.prompts import motion_prompt

from .conftest import make_clip, make_color_image, make_tone, pixel_at, requires_ffmpeg

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _example() -> dict[str, Any]:
    return json.loads(json.dumps(EXAMPLE))


def _settings() -> Settings:
    settings = Settings()
    settings.sand_api_key = "sk"
    settings.clips.poll_interval = 0
    return settings


# ---------------------------------------------------------------- prompt


def test_motion_prompt_keeps_the_style_and_stays_silent() -> None:
    script = Script.model_validate(EXAMPLE)
    prompt = motion_prompt(script, script.scenes[7])  # crash_zoom
    assert "exact style of the first frame" in prompt
    assert script.scenes[7].shot.action in prompt
    assert "crash-zoom" in prompt and "Limited animation" in prompt
    assert "No speech" in prompt and "no on-screen text" in prompt
    assert "Static camera" in motion_prompt(script, script.scenes[0])


def test_clip_length_covers_the_scene_within_the_model_limits() -> None:
    settings = Settings()
    assert clip_length(2.1, settings) == 4
    assert clip_length(4.0, settings) == 5  # 4.0 + 0.3 margin
    assert clip_length(4.6, settings) == 5
    assert clip_length(45, settings) == 30


# ---------------------------------------------------------------- client


class FakeResponse:
    def __init__(self, status: int, payload: dict[str, Any] | None = None, content: bytes = b"") -> None:
        self.status_code = status
        self.payload = payload or {}
        self.content = content
        self.text = json.dumps(self.payload)

    def json(self) -> dict[str, Any]:
        return self.payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> SandClient:
    for method in (SandClient.create, SandClient.get, SandClient.download):
        monkeypatch.setattr(method.retry, "sleep", lambda _: None)  # type: ignore[attr-defined]
    sand = SandClient(_settings(), sleep=lambda _: None)
    sand.min_gap = 0
    return sand


def test_create_sends_the_key_frame_as_first_frame(
    tmp_path: Path, client: SandClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    answers = [FakeResponse(429, {"error": {"code": "RateLimitExceeded"}}), FakeResponse(200, {"id": "task-1"})]

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        sent.append({"url": url, "headers": headers, "json": json})
        return answers.pop(0)

    monkeypatch.setattr(requests, "post", fake_post)
    frame = tmp_path / "scene_00.png"
    frame.write_bytes(b"frame")
    assert client.create("a prompt", frame, 5) == "task-1"
    assert len(sent) == 2, "a 429 means no task was created: it is retried"
    body = sent[1]["json"]
    assert sent[1]["url"] == "https://api.sand.ai/compatible/ark/api/v3/contents/generations/tasks"
    assert sent[1]["headers"]["Authorization"] == "Bearer sk"
    assert body["model"] == "magi-2" and body["duration"] == 5 and body["ratio"] == "9:16"
    assert body["resolution"] == "1080p" and body["generate_audio"] is False and body["enhance_prompt"] is False
    assert body["content"][0] == {"type": "text", "text": "a prompt"}
    image = body["content"][1]
    assert image["role"] == "first_frame"
    assert image["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(b"frame").decode()


def test_create_is_never_resent_after_a_server_error(
    tmp_path: Path, client: SandClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fake_post(*_: Any, **__: Any) -> FakeResponse:
        calls.append(1)
        return FakeResponse(503, {"error": {"code": "ServiceUnavailable", "message": "busy"}})

    monkeypatch.setattr(requests, "post", fake_post)
    frame = tmp_path / "f.png"
    frame.write_bytes(b"x")
    with pytest.raises(SandAPIError, match="ServiceUnavailable"):
        client.create("p", frame, 4)
    assert len(calls) == 1, "creation is billed and not idempotent"


def test_wait_polls_until_the_video_is_ready(client: SandClient, monkeypatch: pytest.MonkeyPatch) -> None:
    statuses = [
        FakeResponse(200, {"status": "queued"}),
        FakeResponse(500, {"error": {"code": "InternalServiceError"}}),  # a failed read is retried
        FakeResponse(200, {"status": "running"}),
        FakeResponse(200, {"status": "succeeded", "content": {"video_url": "https://cdn/v.mp4"}}),
    ]
    urls: list[str] = []

    def fake_get(url: str, headers: dict[str, str], timeout: int) -> FakeResponse:
        urls.append(url)
        return statuses.pop(0)

    monkeypatch.setattr(requests, "get", fake_get)
    assert client.wait("t1") == "https://cdn/v.mp4"
    assert urls[-1].endswith("/contents/generations/tasks/t1") and len(urls) == 4

    monkeypatch.setattr(
        requests,
        "get",
        lambda *_, **__: FakeResponse(
            200, {"status": "failed", "error": {"code": "InputSensitiveContentDetected", "message": "refused"}}
        ),
    )
    with pytest.raises(SandAPIError, match="InputSensitiveContentDetected"):
        client.wait("t2")

    monkeypatch.setattr(requests, "get", lambda *_, **__: FakeResponse(200, {"status": "running"}))
    client.settings.clips.timeout_minutes = 0
    with pytest.raises(ClipStillRunning):
        client.wait("t3")


# ------------------------------------------------------------- generator


class FakeSand(SandClient):
    """Records the tasks, and writes a clip of the requested length when downloaded."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings, sleep=lambda _: None)
        self.created: list[tuple[str, int]] = []
        self.waited: list[str] = []
        self.still_running: set[str] = set()
        self.short_by = 0.0

    def create(self, prompt: str, first_frame: Path, duration: int) -> str:
        task = f"{first_frame.stem}-{len(self.created)}"
        self.created.append((task, duration))
        return task

    def wait(self, task_id: str) -> str:
        self.waited.append(task_id)
        if task_id in self.still_running:
            raise ClipStillRunning(f"tâche {task_id} toujours en cours (running)")
        duration = next(d for t, d in self.created if t == task_id)
        return f"https://cdn/{task_id}?d={duration}"

    def download(self, url: str, target: Path) -> Path:
        seconds = float(url.split("d=")[1]) - self.short_by
        return make_clip(target, "green", seconds)

    def scenes(self, start: int = 0) -> list[str]:
        return sorted(task.split("-")[0] for task, _ in self.created[start:])


def _keyframes(tmp_path: Path, count: int) -> list[Path]:
    frames = tmp_path / "visuals"
    frames.mkdir()
    return [make_color_image(frames / f"scene_{i:02d}.png", "red", "360x640") for i in range(count)]


@pytest.mark.slow
@requires_ffmpeg
def test_every_scene_gets_a_long_enough_clip_once(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    durations = [3.4] * count
    durations[4] = 6.2
    clips = gen.generate(script, frames, durations, tmp_path / "clips")
    assert [c.name for c in clips] == [f"scene_{i:02d}.mp4" for i in range(count)]
    lengths = dict(sand.created)
    assert lengths["scene_00-0"] == 4 and lengths[next(t for t, _ in sand.created if t.startswith("scene_04"))] == 7
    assert probe_duration(clips[4]) == pytest.approx(7, abs=0.1)
    assert "Animations générées par IA (magi-2)" in (tmp_path / "credits.txt").read_text(encoding="utf-8")

    # Nothing changed, or a scene slightly longer (the clip can be slowed down): nothing is paid again.
    start = len(sand.created)
    durations[1] = 4.6  # 4 s clip at 0.8 x covers 5 s
    gen.generate(script, frames, durations, tmp_path / "clips")
    assert sand.scenes(start) == []

    # A new key frame, a new shot, or a scene too long for its clip: only those scenes.
    make_color_image(frames[2], "blue", "360x640")
    script["scenes"][3]["shot"]["camera"] = "slow_pan"
    durations[5] = 6.0  # 4 s clip at 0.8 x only covers 5 s
    gen.generate(script, frames, durations, tmp_path / "clips")
    assert sand.scenes(start) == ["scene_02", "scene_03", "scene_05"]

    start = len(sand.created)
    gen.generate(script, frames, durations, tmp_path / "clips", force={0})
    assert sand.scenes(start) == ["scene_00"]


@pytest.mark.slow
@requires_ffmpeg
def test_a_task_still_running_is_resumed_not_paid_twice(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    sand.still_running = {"scene_01-1"}
    with pytest.raises(RuntimeError, match="scène 2 \\(toujours en cours"):
        gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    index = gen.load_index(tmp_path / "clips")
    assert index.scenes["1"].status == "pending" and index.scenes["1"].task_id == "scene_01-1"

    sand.still_running = set()
    start = len(sand.created)
    gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    assert sand.scenes(start) == []
    assert sand.waited[-1] == "scene_01-1"
    assert gen.load_index(tmp_path / "clips").scenes["1"].status == "done"

    # Redone on purpose but not ready in time: the old clip stays on disk, yet the new task is resumed.
    task = f"scene_02-{len(sand.created)}"
    sand.still_running = {task}
    with pytest.raises(RuntimeError, match="scène 3"):
        gen.generate(script, frames, [3.0] * count, tmp_path / "clips", force={2})
    sand.still_running = set()
    start = len(sand.created)
    gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    assert sand.scenes(start) == [] and sand.waited[-1] == task
    assert gen.load_index(tmp_path / "clips").scenes["2"].task_id == task


@pytest.mark.slow
@requires_ffmpeg
def test_clip_dropped_by_hand_is_kept_and_key_is_required(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    out = tmp_path / "clips"
    out.mkdir()
    make_clip(out / "scene_03.mov", "blue", 2.0)
    gen.generate(script, frames, [3.0] * count, out)
    assert "scene_03" not in sand.scenes()
    assert gen.load_index(out).scenes["3"].status == "manual"

    settings.sand_api_key = ""
    with pytest.raises(ValueError, match="SAND_API_KEY"):
        gen.generate(script, frames, [3.0] * count, out, force={0})


# -------------------------------------------------------------- assembly


def test_command_uses_the_clips_and_fits_them_to_the_scenes(tmp_path: Path) -> None:
    settings = Settings()
    cmd = Assembler(settings).build_command(
        [tmp_path / "clip.mp4", tmp_path / "still.jpg"],
        [3.0, 2.0],
        tmp_path / "voice.mp3",
        tmp_path / "captions.ass",
        tmp_path / "out.mp4",
        clip_durations=[2.0, None],
    )
    assert cmd.count("-loop") == 1, "only the still is looped"
    graph = cmd[cmd.index("-filter_complex") + 1]
    clip_chain = graph.split(";")[0]
    assert clip_chain.startswith("[1:v]setpts=1.2500*(PTS-STARTPTS)"), "2 s for 3 s: slowed to 0.8 x at most"
    assert "tpad=stop_mode=clone:stop_duration=3.000" in clip_chain and "trim=duration=3.000" in clip_chain
    assert "zoompan" in graph.split(";")[1]


@pytest.mark.slow
@requires_ffmpeg
def test_render_mixes_clips_and_stills(tmp_path: Path) -> None:
    clip = make_clip(tmp_path / "clip.mp4", "green", 1.5)
    blue = make_color_image(tmp_path / "blue.png", "blue")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    captions = tmp_path / "captions.ass"
    captions.write_text(Path("examples/captions_example.ass").read_text(encoding="utf-8"), encoding="utf-8")
    settings = Settings()
    settings.assembler.ken_burns = False
    out = Assembler(settings).assemble(
        [tmp_path / "unused.png", blue], [2.5, 1.5], voice, captions, tmp_path / "out.mp4", clips=[clip, None]
    )
    assert probe_duration(out) == pytest.approx(4.0, abs=0.15)
    r, g, b = pixel_at(out, 2.2, y=960)  # past the end of the 1.5 s clip: slowed, then held
    assert g > 100 and r < 60 and b < 60
    r, _g, b = pixel_at(out, 3.5, y=960)
    assert b > 200 and r < 60


@requires_ffmpeg
def test_caption_mentions_the_animations(tmp_path: Path) -> None:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(_example()), encoding="utf-8")
    (tmp_path / "credits.txt").write_text(
        "Illustrations générées par IA (gemini-3.1-flash-image)\nAnimations générées par IA (magi-2)\n",
        encoding="utf-8",
    )
    make_tone(tmp_path / rs.FINAL, 1.0)
    content = PostContent.from_run(tmp_path)
    assert "Illustrations et animations générées par IA." in content.caption


# ------------------------------------------------------------- WaveSpeed


def _wavespeed_settings() -> Settings:
    settings = Settings()
    settings.wavespeed_api_key = "ws"
    settings.clips.poll_interval = 0
    return settings


@pytest.fixture
def wavespeed(monkeypatch: pytest.MonkeyPatch) -> WaveSpeedClient:
    for method in (WaveSpeedClient.upload, WaveSpeedClient._submit, WaveSpeedClient.get):
        monkeypatch.setattr(method.retry, "sleep", lambda _: None)  # type: ignore[attr-defined]
    ws = WaveSpeedClient(_wavespeed_settings(), sleep=lambda _: None)
    ws.min_gap = ws.read_gap = 0
    return ws


def test_provider_setting_picks_the_client() -> None:
    settings = Settings()
    assert isinstance(make_client(settings), WaveSpeedClient), "WaveSpeed is the default"
    settings.clips.provider = "sandai"
    assert isinstance(make_client(settings), SandClient)
    settings.clips.provider = "fal"
    with pytest.raises(ValueError, match=r"clips\.provider inconnu"):
        make_client(settings)


def test_wavespeed_uploads_the_key_frame_then_sends_its_url(
    tmp_path: Path, wavespeed: WaveSpeedClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    posts: list[dict[str, Any]] = []
    puts: list[dict[str, Any]] = []
    ticket = {
        "code": 200,
        "message": "success",
        "data": {
            "type": "image",
            "download_url": "https://cdn.wavespeed/f.png",
            "upload": {"method": "PUT", "url": "https://signed/put", "headers": {"If-None-Match": "*"}},
        },
    }
    answers = [
        FakeResponse(200, ticket),
        FakeResponse(429, {"code": 429, "message": "rate limit"}),
        FakeResponse(200, {"code": 200, "message": "success", "data": {"id": "pred-1", "status": "created"}}),
    ]

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        posts.append({"url": url, "headers": headers, "json": json})
        return answers.pop(0)

    def fake_request(method: str, url: str, headers: dict[str, str], data: bytes, timeout: int) -> FakeResponse:
        puts.append({"method": method, "url": url, "headers": headers, "data": data})
        return FakeResponse(200)

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests, "request", fake_request)
    frame = tmp_path / "scene_00.png"
    frame.write_bytes(b"frame")
    assert wavespeed.create("a prompt", frame, 5) == "pred-1"

    upload = posts[0]
    assert upload["url"] == "https://api.wavespeed.ai/api/v3/media/uploads"
    assert upload["headers"]["Authorization"] == "Bearer ws"
    assert upload["json"] == {"filename": "scene_00.png", "size": 5, "content_type": "image/png"}
    assert puts == [
        {
            "method": "PUT",
            "url": "https://signed/put",
            "headers": {"If-None-Match": "*", "Content-Type": "image/png"},
            "data": b"frame",
        }
    ], "the signed URL gets the bytes, without the API key"

    assert len(posts) == 3, "a 429 means no task was created: the submit is retried, not the upload"
    submit = posts[2]
    assert submit["url"] == "https://api.wavespeed.ai/api/v3/sand-ai/magi-2/image-to-video"
    assert submit["json"] == {
        "image": "https://cdn.wavespeed/f.png",
        "prompt": "a prompt",
        "duration": 5,
        "aspect_ratio": "9:16",
        "generate_audio": False,
    }


def test_wavespeed_submit_is_never_resent_after_a_server_error(
    tmp_path: Path, wavespeed: WaveSpeedClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wavespeed, "upload", lambda _: "https://cdn/f.png")
    calls = []

    def fake_post(*_: Any, **__: Any) -> FakeResponse:
        calls.append(1)
        return FakeResponse(502, {"code": 502, "message": "bad gateway"})

    monkeypatch.setattr(requests, "post", fake_post)
    frame = tmp_path / "f.png"
    frame.write_bytes(b"x")
    with pytest.raises(ClipAPIError, match="bad gateway"):
        wavespeed.create("p", frame, 4)
    assert len(calls) == 1, "creation is billed and not idempotent"

    # An error reported inside a 200 envelope is an error too.
    monkeypatch.setattr(requests, "post", lambda *_, **__: FakeResponse(200, {"code": 401, "message": "top up"}))
    with pytest.raises(ClipAPIError, match="top up"):
        wavespeed.create("p", frame, 4)


def test_wavespeed_wait_polls_the_result_until_completed(
    wavespeed: WaveSpeedClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def result(status: str, **extra: Any) -> FakeResponse:
        return FakeResponse(200, {"code": 200, "message": "success", "data": {"id": "p1", "status": status, **extra}})

    statuses = [
        result("created", outputs=[]),
        FakeResponse(503, {"code": 503, "message": "busy"}),  # a failed read is retried
        result("processing", outputs=[]),
        result("completed", outputs=["https://cdn/v.mp4"]),
    ]
    urls: list[str] = []

    def fake_get(url: str, headers: dict[str, str], timeout: int) -> FakeResponse:
        urls.append(url)
        return statuses.pop(0)

    monkeypatch.setattr(requests, "get", fake_get)
    assert wavespeed.wait("p1") == "https://cdn/v.mp4"
    assert urls[-1] == "https://api.wavespeed.ai/api/v3/predictions/p1/result" and len(urls) == 4

    monkeypatch.setattr(requests, "get", lambda *_, **__: result("completed", outputs=[{"url": "https://cdn/w.mp4"}]))
    assert wavespeed.wait("p2") == "https://cdn/w.mp4"

    monkeypatch.setattr(requests, "get", lambda *_, **__: result("failed", error="content flagged"))
    with pytest.raises(ClipAPIError, match="content flagged"):
        wavespeed.wait("p3")

    monkeypatch.setattr(requests, "get", lambda *_, **__: result("processing"))
    wavespeed.settings.clips.timeout_minutes = 0
    with pytest.raises(ClipStillRunning):
        wavespeed.wait("p4")


class FakeWaveSpeed(FakeSand):
    name = "wavespeed"
    label = "WaveSpeedAI"
    key_env = "WAVESPEED_API_KEY"

    @property
    def api_key(self) -> str:
        return self.settings.wavespeed_api_key

    def key_parts(self) -> list[str]:
        return [str(False)]


@pytest.mark.slow
@requires_ffmpeg
def test_switching_provider_keeps_finished_clips_but_not_pending_tasks(tmp_path: Path) -> None:
    settings = _settings()
    settings.wavespeed_api_key = "ws"
    sand = FakeSand(settings)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    sand.still_running = {"scene_01-1"}
    with pytest.raises(RuntimeError, match="scène 2"):
        ClipGenerator(settings, client=sand).generate(script, frames, [3.0] * count, tmp_path / "clips")
    index = ClipGenerator.load_index(tmp_path / "clips")
    assert index.scenes["0"].provider == "sandai" and index.scenes["1"].status == "pending"

    ws = FakeWaveSpeed(settings)
    gen = ClipGenerator(settings, client=ws)
    gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    assert ws.scenes() == ["scene_01"], "finished clips are not paid again; Sand's task cannot be resumed here"
    assert gen.load_index(tmp_path / "clips").scenes["1"].provider == "wavespeed"

    settings.wavespeed_api_key = ""
    with pytest.raises(ValueError, match="WAVESPEED_API_KEY manquant"):
        gen.generate(script, frames, [3.0] * count, tmp_path / "clips", force={0})


# ------------------------------------------------------- selection of scenes


@pytest.mark.slow
@requires_ffmpeg
def test_only_the_selected_scenes_are_animated_and_paid(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    durations = [3.4] * count
    out = tmp_path / "clips"

    ClipGenerator.set_selection(out, [0, 2], count)
    clips = gen.generate(script, frames, durations, out)
    assert [c is not None for c in clips] == [i in (0, 2) for i in range(count)]
    assert sand.scenes() == ["scene_00", "scene_02"]

    # Nothing changed: the selected clips are reused, nothing is paid again.
    start = len(sand.created)
    assert gen.generate(script, frames, durations, out) == clips
    assert sand.scenes(start) == []


@pytest.mark.slow
@requires_ffmpeg
def test_a_deselected_clip_is_kept_and_reselecting_it_costs_nothing(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    durations = [3.4] * count
    out = tmp_path / "clips"
    gen.generate(script, frames, durations, out)
    assert (out / "scene_02.mp4").exists()

    ClipGenerator.set_selection(out, [0], count)
    kept = gen.generate(script, frames, durations, out)
    assert kept[2] is None, "not in the video, but the file is still there"
    assert (out / "scene_02.mp4").exists()

    ClipGenerator.set_selection(out, None, count)
    start = len(sand.created)
    back = gen.generate(script, frames, durations, out)
    assert back[2] == out / "scene_02.mp4"
    assert "scene_02" not in sand.scenes(start)


def test_plan_only_counts_the_selected_scenes(tmp_path: Path) -> None:
    settings = _settings()
    gen = ClipGenerator(settings, client=FakeSand(settings))
    script = _example()
    count = len(script["scenes"])
    out = tmp_path / "clips"
    ClipGenerator.set_selection(out, [1], count)
    frames: list[Path | None] = [None] * count
    todo = gen.plan(script, frames, [3.4] * count, out)
    assert set(todo) == {1}


def test_selection_rejects_scenes_outside_the_script(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="inconnue"):
        ClipGenerator.set_selection(tmp_path, [9], 5)


def test_add_to_selection_only_when_there_is_one(tmp_path: Path) -> None:
    ClipGenerator.add_to_selection(tmp_path, [3], 5)
    assert ClipGenerator.selection(tmp_path) is None, "no selection means every scene: nothing to add to"
    ClipGenerator.set_selection(tmp_path, [0], 5)
    ClipGenerator.add_to_selection(tmp_path, [3], 5)
    assert ClipGenerator.selection(tmp_path) == [0, 3]


@pytest.mark.slow
@requires_ffmpeg
def test_credits_only_mention_animations_the_video_uses(tmp_path: Path) -> None:
    settings = _settings()
    gen = ClipGenerator(settings, client=FakeSand(settings))
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    out = tmp_path / "clips"
    gen.generate(script, frames, [3.4] * count, out)
    assert "Animations générées par IA" in (tmp_path / "credits.txt").read_text(encoding="utf-8")

    ClipGenerator.set_selection(out, [], count)
    gen.generate(script, frames, [3.4] * count, out)
    assert "Animations générées par IA" not in (tmp_path / "credits.txt").read_text(encoding="utf-8")
