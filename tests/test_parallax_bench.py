"""The parallax bench (#166): fake Gemini and fake depth service, real FFmpeg on generated pictures."""

from __future__ import annotations

import json
import subprocess
import threading
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import costs
from video_pipeline import parallax_bench as pb
from video_pipeline import run_state as rs
from video_pipeline.camera import zoom_curve
from video_pipeline.config import Settings
from video_pipeline.main import build_parser
from video_pipeline.run_lock import RunLockedError, run_lock
from video_pipeline.tools import ffmpeg, ffprobe
from video_pipeline.visuals.ai_image import GeminiImageGenerator

from .conftest import make_clip, make_color_image, pixel_at, requires_ffmpeg

SIZE = "216x384"


def _lavfi(path: Path, source: str, vf: str = "") -> Path:
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", source]
    if vf:
        cmd += ["-vf", vf]
    subprocess.run([*cmd, "-frames:v", "1", str(path)], check=True)
    return path


def _settings() -> Settings:
    settings = Settings()
    settings.assembler.fps = 10
    settings.assembler.resolution = SIZE
    settings.gemini_api_key = "fake-gemini"
    return settings


def _run(tmp_path: Path, clip: bool = False) -> Path:
    run = tmp_path / "20261214_test"
    (run / "visuals" / "cast").mkdir(parents=True)
    (run / rs.MANIFEST).write_text("{}", encoding="utf-8")
    (run / rs.SCRIPT).write_text(json.dumps({"scenes": [{"shot": {"characters": ["roi"]}}]}), encoding="utf-8")
    make_color_image(run / "visuals" / "scene_00.png", "0x3070c0", "432x768")
    make_color_image(run / "visuals" / "cast" / "roi.png", "red", "64x64")
    if clip:
        (run / "clips").mkdir()
        make_clip(run / "clips" / "scene_00.mp4", "orange", 4, "216x384")
    return run


class Fakes:
    def __init__(self) -> None:
        self.gemini = 0
        self.uploads = 0
        self.submits = 0
        self.polls = 0
        self.prompts: list[str] = []
        self.references: list[int] = []


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Fakes:
    f = Fakes()
    monkeypatch.setenv(pb.ATLAS_KEY, "fake-atlas-key")

    def generate(self: GeminiImageGenerator, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        f.gemini += 1
        f.prompts.append(prompt)
        f.references.append(len(references or []))
        if "green" in prompt:
            _lavfi(target, "color=c=0x00FF00:s=216x384,drawbox=x=70:y=120:w=80:h=160:color=red:t=fill")
        else:
            _lavfi(target, "color=c=0x3070c0:s=216x384")
        costs.record("gemini", 0.067, model="fake", quantity={"images": 1.0}, settings=Settings())
        return target

    def upload(self: pb.AtlasDepthClient, path: Path) -> str:
        f.uploads += 1
        return "https://files.example/up.png"

    def submit(self: pb.AtlasDepthClient, url: str) -> str:
        f.submits += 1
        return "task-1"

    def wait(self: pb.AtlasDepthClient, task: str, timeout: float = 300, every: float = 3) -> str:
        f.polls += 1
        return "https://files.example/depth.png"

    def download(url: str, target: Path) -> Path:
        return _lavfi(target, f"color=c=gray:s={SIZE}", "format=gray,geq=lum='255*X/W'")

    monkeypatch.setattr(GeminiImageGenerator, "generate", generate)
    monkeypatch.setattr(pb.AtlasDepthClient, "upload", upload)
    monkeypatch.setattr(pb.AtlasDepthClient, "submit", submit)
    monkeypatch.setattr(pb.AtlasDepthClient, "wait", wait)
    monkeypatch.setattr(pb.AtlasDepthClient, "download", staticmethod(download))
    return f


def test_parse_scenes() -> None:
    assert pb.parse_scenes("5, 2,2,9") == [2, 5, 9]
    with pytest.raises(ValueError, match="--scenes"):
        pb.parse_scenes("a,b")
    with pytest.raises(ValueError, match="limité"):
        pb.parse_scenes("0,1,2,3,4,5")


def test_command_is_registered() -> None:
    args = build_parser().parse_args(["bench-parallax", "output/run", "--scenes", "2,5"])
    assert args.command == "bench-parallax" and args.yes is False


@requires_ffmpeg
def test_without_yes_nothing_is_called_or_written(tmp_path: Path, fakes: Fakes, capsys: Any) -> None:
    run = _run(tmp_path)
    before = sorted(p.name for p in run.rglob("*"))
    result = pb.run(_settings(), run, [0], confirmed=False)
    assert (fakes.gemini, fakes.uploads, fakes.submits) == (0, 0, 0)
    assert sorted(p.name for p in run.rglob("*")) == before
    assert result["paid"] is False and result["total_usd"] == pytest.approx(0.067 * 2 + 0.002)
    assert "Rien n'a été payé" in capsys.readouterr().out


@requires_ffmpeg
def test_missing_key_is_refused_before_any_call(tmp_path: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(pb.ATLAS_KEY)
    with pytest.raises(ValueError, match="ATLAS_API_KEY"):
        pb.run(_settings(), _run(tmp_path), [0], confirmed=True)
    assert fakes.gemini == 0


def test_scene_without_key_frame_is_refused(tmp_path: Path, fakes: Fakes) -> None:
    with pytest.raises(ValueError, match="image clé"):
        pb.run(_settings(), _run(tmp_path), [3], confirmed=False)


@requires_ffmpeg
def test_full_bench_renders_exact_videos_and_pays_once(tmp_path: Path, fakes: Fakes) -> None:
    run = _run(tmp_path, clip=True)
    settings = _settings()
    pb.run(settings, run, [0], confirmed=True)
    assert (fakes.gemini, fakes.uploads, fakes.submits) == (2, 1, 1)
    assert fakes.references == [1, 2]  # the background gets the frame, the characters get the frame + the cast
    folder = run / pb.BENCH_DIR
    index = pb.BenchIndex.load(folder)
    scene = index.scenes["0"]
    assert sorted({v.variant for v in scene.variants}) == ["V0", "V1", "V2", "V3"]
    assert len(scene.variants) == 8
    for v in scene.variants:
        path = folder / v.file
        assert not Path(v.file).is_absolute() and path.is_file()
        probe = subprocess.run(
            [
                ffprobe(),
                "-v",
                "error",
                "-count_frames",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_read_frames",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert int(probe.stdout.strip()) == v.seconds * 10
        # no hole: the first and the last frame are drawn (not black)
        for t in (0, v.seconds - 0.2):
            assert sum(pixel_at(path, t, 100, 190)) > 60
    assert (folder / pb.PAGE).is_file()
    # costs: the depth call is recorded once under the step « bench »
    entries = [e for e in costs.load_entries(run / "costs.jsonl") if e.service == "atlascloud"]
    assert len(entries) == 1 and entries[0].step == "bench" and entries[0].usd == 0.002
    # no key anywhere in what the bench wrote
    for path in folder.rglob("*"):
        if path.suffix in (".json", ".html"):
            assert "fake-atlas-key" not in path.read_text(encoding="utf-8")
    # the run itself is untouched: the bench only writes in its folder (and the cost journal)
    assert not (run / "final.mp4").exists()


@requires_ffmpeg
def test_second_run_reuses_everything(tmp_path: Path, fakes: Fakes) -> None:
    run = _run(tmp_path)
    settings = _settings()
    pb.run(settings, run, [0], confirmed=True)
    first = pb.BenchIndex.load(run / pb.BENCH_DIR).scenes["0"]
    assert {v.variant for v in first.variants} == {"V0", "V1", "V2"}  # no clip: no V3
    mtimes = {v.file: (run / pb.BENCH_DIR / v.file).stat().st_mtime_ns for v in first.variants}
    plan = pb.make_plan(settings, run, [0])
    assert plan[0].usd == 0 and plan[0].gemini_images == 0 and plan[0].depth_calls == 0
    pb.run(settings, run, [0], confirmed=True)
    assert (fakes.gemini, fakes.uploads, fakes.submits) == (2, 1, 1)
    assert mtimes == {v.file: (run / pb.BENCH_DIR / v.file).stat().st_mtime_ns for v in first.variants}


@requires_ffmpeg
def test_a_pending_depth_task_is_polled_never_recreated(tmp_path: Path, fakes: Fakes) -> None:
    run = _run(tmp_path)
    folder = run / pb.BENCH_DIR
    folder.mkdir()
    index = pb.BenchIndex()
    index.scenes["0"] = pb.SceneBench(depth_task="task-old")
    index.save(folder)
    pb.run(_settings(), run, [0], confirmed=True)
    assert fakes.submits == 0 and fakes.uploads == 0 and fakes.polls == 1


@requires_ffmpeg
def test_the_run_lock_is_taken(tmp_path: Path, fakes: Fakes) -> None:
    run = _run(tmp_path)
    held, release = threading.Event(), threading.Event()

    def hold() -> None:
        with run_lock(run, "other"):
            held.set()
            release.wait(10)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    try:
        with pytest.raises(RunLockedError):
            pb.run(_settings(), run, [0], confirmed=True)
    finally:
        release.set()
        thread.join()
    assert fakes.gemini == 0


def test_planes_never_move_faster_than_the_bound() -> None:
    settings = Settings()
    limit = settings.assembler.max_zoom_step
    for shares in (pb.SHARES_V1, pb.SHARES_V2):
        for frames in (120, 210):
            curves = [zoom_curve(pb.plane_plan(settings, frames, share)) for share in shares]
            for curve in curves:
                assert len(curve) == frames
                assert all(b >= a - 1e-9 for a, b in pairwise(curve))  # one way only
                assert max(abs(b - a) for a, b in pairwise(curve)) <= limit + 1e-9
            assert curves[-1][-1] >= curves[0][-1]  # the near plane travels at least as far as the far one


@requires_ffmpeg
def test_green_is_keyed_out(tmp_path: Path) -> None:
    source = _lavfi(tmp_path / "g.png", "color=c=0x00FF00:s=100x100,drawbox=x=30:y=30:w=40:h=40:color=red:t=fill")
    keyed = pb.key_out_green(source, tmp_path / "k.png")
    alpha = subprocess.run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-i",
            str(keyed),
            "-vf",
            "format=rgba,extractplanes=a,crop=1:1:5:5,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    ).stdout
    centre = subprocess.run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-i",
            str(keyed),
            "-vf",
            "format=rgba,extractplanes=a,crop=1:1:50:50,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    ).stdout
    assert alpha[0] == 0 and centre[0] == 255


def test_page_hides_names_and_uses_relative_paths(tmp_path: Path) -> None:
    index = pb.BenchIndex()
    index.scenes["2"] = pb.SceneBench(
        variants=[
            pb.VariantResult(
                variant=v,
                seconds=s,
                file=f"scene_02_{v}_{s}s.mp4",
                key="k",
                frames=s * 10,
                render_seconds=1.5,
                size_bytes=1000,
            )
            for v in ("V0", "V1", "V2")
            for s in pb.SECONDS
        ]
    )
    page = pb.write_page(tmp_path, index, [2], "run").read_text(encoding="utf-8")
    assert 'class="name" hidden' in page and "Pas de clip IA" in page
    assert 'src="scene_02_V1_4s.mp4"' in page and "/home" not in page
    for banned in ("color-mix", ":has(", "@container", "@layer"):
        assert banned not in page


def test_atlas_http_flow_sends_the_key_only_to_atlas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []

    class Resp:
        def __init__(self, body: Any = None, content: bytes = b"") -> None:
            self._body, self.content = body, content

        def raise_for_status(self) -> None: ...

        def json(self) -> Any:
            return self._body

    def post(url: str, **kw: Any) -> Resp:
        calls.append(("POST", url, kw))
        return Resp(
            {"url": "https://files.example/up.png"}
            if url.endswith("uploadMedia")
            else {"code": 200, "data": {"id": "p1", "status": "processing"}}
        )

    def get(url: str, **kw: Any) -> Resp:
        calls.append(("GET", url, kw))
        if "prediction" in url:
            return Resp({"data": {"status": "completed", "outputs": ["https://cdn.example/depth.png"]}})
        return Resp(content=b"PNG")

    monkeypatch.setattr(pb.requests, "post", post)
    monkeypatch.setattr(pb.requests, "get", get)
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    client = pb.AtlasDepthClient("secret-key")
    url = client.upload(image)
    task = client.submit(url)
    out = client.download(client.wait(task, every=0), tmp_path / "d.png")
    assert task == "p1" and out.read_bytes() == b"PNG"
    submit = next(kw for method, u, kw in calls if u.endswith("generateImage"))
    assert submit["json"] == {"model": pb.ATLAS_MODEL, "image": "https://files.example/up.png"}
    for _, u, kw in calls:
        has_key = "secret-key" in json.dumps(kw.get("headers", {}))
        assert has_key == u.startswith(pb.ATLAS_BASE)
