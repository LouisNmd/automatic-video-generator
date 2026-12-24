"""Self update (#366): no network, fake apps in temporary folders, the real exchange script."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline import __version__
from video_pipeline.app import self_update, updates
from video_pipeline.app.self_update import BUNDLE_ID, SelfUpdater, System, UpdateError
from video_pipeline.core.run_lock import run_lock

SCRIPT = Path(self_update.__file__).with_name("swap.sh")


def fake_app(path: Path, version: str, *, bundle: str = BUNDLE_ID, macos: str = "12.0") -> Path:
    (path / "Contents" / "MacOS").mkdir(parents=True)
    (path / "Contents" / "version").write_text(version)
    plist = {"CFBundleIdentifier": bundle, "CFBundleShortVersionString": version, "LSMinimumSystemVersion": macos}
    (path / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist))
    return path


def version_of(app: Path) -> str:
    return (app / "Contents" / "version").read_text()


def zipped(tmp: Path, version: str, **kwargs: Any) -> bytes:
    app = fake_app(tmp / "build" / "Video Generator.app", version, **kwargs)
    archive = tmp / "build.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for file in app.rglob("*"):
            z.write(file, file.relative_to(app.parent))
    data = archive.read_bytes()
    shutil.rmtree(tmp / "build")
    return data


def unpack(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        z.extractall(target)


class Download:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __enter__(self) -> Download:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def raise_for_status(self) -> None:
        pass

    def iter_content(self, size: int) -> Any:
        yield from (self.data[i : i + 100] for i in range(0, len(self.data), 100))


@pytest.fixture
def support(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "Application Support"
    folder.mkdir()
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(folder))
    return folder


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    # Spaces, an apostrophe and accents: nothing is ever pasted into the script.
    return fake_app(tmp_path / "Dossier d'été" / "Video Generator.app", __version__)


def publish(monkeypatch: pytest.MonkeyPatch, data: bytes, **asset: Any) -> None:
    values = {"url": "https://github.invalid/a.zip", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    values.update(asset)
    info = updates.UpdateInfo(current=__version__, latest="99.0.0", available=True, size=values["size"])
    monkeypatch.setattr(updates, "latest_release", lambda *a, **k: (info, updates.Asset(**values)))
    monkeypatch.setattr(self_update.requests, "get", lambda *a, **k: Download(data))


def updater(app: Path | None, *, tasks: int = 0, workdir: Path | None = None, **system: Any) -> SelfUpdater:
    values: dict[str, Any] = {"unpack": unpack, "signature_ok": lambda p: True, "quarantined": lambda p: False}
    values.update(system)
    return SelfUpdater(System(app=app, **values), lambda: tasks, lambda: workdir)


def staged(app: Path) -> Path:
    return app.parent / self_update.SIDE_FOLDER / "new" / "Video Generator.app"


def test_a_checked_download_is_ready(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(monkeypatch, zipped(tmp_path, "99.0.0"))
    u = updater(installed)
    u.start_download()
    assert u.wait().phase == "ready"
    assert version_of(staged(installed)) == "99.0.0"
    assert not (support / "update" / "download").exists()
    assert version_of(installed) == __version__


@pytest.mark.parametrize(
    ("case", "asset", "build", "system", "message"),
    [
        ("digest", {"sha256": "0" * 64}, {}, {}, "ne correspond pas"),
        ("size", {"size": 5}, {}, {}, "ne correspond pas"),
        ("bundle", {}, {"bundle": "com.other"}, {}, "n'est pas Video Generator"),
        ("macos", {}, {"macos": "99.0"}, {"macos": "15.1"}, "demande macOS"),
        ("signature", {}, {}, {"signature_ok": lambda p: False}, "signature"),
        ("quarantine", {}, {}, {"quarantined": lambda p: True}, "quarantaine"),
    ],
)
def test_a_wrong_download_is_refused_and_leaves_nothing(
    tmp_path: Path,
    support: Path,
    installed: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    asset: dict[str, Any],
    build: dict[str, str],
    system: dict[str, Any],
    message: str,
) -> None:
    publish(monkeypatch, zipped(tmp_path, "99.0.0", **build), **asset)
    u = updater(installed, **system)
    u.start_download()
    progress = u.wait()
    assert progress.phase == "error" and message in str(progress.error)
    assert not staged(installed).exists() and not (support / "update" / "download").exists()
    assert version_of(installed) == __version__
    with pytest.raises(UpdateError, match="Aucune version téléchargée"):
        u.install()


def test_wrong_version_missing_digest_and_full_disk(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(monkeypatch, zipped(tmp_path, "98.0.0"))
    u = updater(installed)
    u.start_download()
    assert "n'est pas la version 99.0.0" in str(u.wait().error)
    publish(monkeypatch, b"x", sha256="")
    with pytest.raises(UpdateError, match="empreinte"):
        updater(installed).start_download()
    publish(monkeypatch, b"x", url="http://example.invalid/a.zip")
    with pytest.raises(UpdateError, match="HTTPS"):
        updater(installed).start_download()
    publish(monkeypatch, b"x")
    monkeypatch.setattr(self_update.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(1, 1, 0))
    u = updater(installed)
    u.start_download()
    assert "espace disque" in str(u.wait().error)
    assert not staged(installed).exists()


def test_cancel_leaves_nothing(tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish(monkeypatch, zipped(tmp_path, "99.0.0"))
    u = updater(installed)
    u.start_download()
    u.cancel()
    assert u.progress.phase == "idle"
    assert not staged(installed).exists() and not (support / "update" / "download").exists()


def test_refusals(tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(UpdateError, match="application installée"):
        updater(None).check_ready()
    with pytest.raises(UpdateError, match="tâche est en cours"):
        updater(installed, tasks=1).check_ready()
    moved = fake_app(tmp_path / "AppTranslocation" / "Video Generator.app", __version__)
    with pytest.raises(UpdateError, match="Applications"):
        updater(moved).check_ready()
    monkeypatch.setattr(self_update.os, "access", lambda *a: False)
    with pytest.raises(UpdateError, match="Applications"):
        updater(installed).check_ready()
    monkeypatch.undo()
    run = tmp_path / "work" / "output" / "ma-video"
    run.mkdir(parents=True)
    with run_lock(run, "generate"), pytest.raises(UpdateError, match="ma-video"):
        updater(installed, workdir=tmp_path / "work").check_ready()


# ------------------------------------------------------------- the real script


def opener(tmp_path: Path, marker_for: str) -> Path:
    """Stands for /usr/bin/open: notes what it opens; a version named ``marker_for`` writes the start marker."""
    path = tmp_path / "open.sh"
    path.write_text(
        f"""#!/bin/sh
v=$(cat "$1/Contents/version")
echo "$v" >> "{tmp_path}/opened"
if [ "$v" = "{marker_for}" ]; then
  : > "$VIDEO_GEN_APP_SUPPORT/update/started-$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['id'])" \
"$VIDEO_GEN_APP_SUPPORT/update/state.json").json"
else
  mkdir -p "{tmp_path}/bin-$v" && cp "$(command -v sleep)" "{tmp_path}/bin-$v/Video Generator"
  "{tmp_path}/bin-$v/Video Generator" 60 >/dev/null 2>&1 &
  echo $! > "{tmp_path}/stuck-$v"
fi
"""
    )
    path.chmod(0o755)
    return path


def exchange(u: SelfUpdater, action: str) -> None:
    """Run the exchange to its end, the « app » being a process that has just exited."""
    commands: list[list[str]] = []
    u._spawn = commands.append  # type: ignore[method-assign]
    getattr(u, action)()
    done = subprocess.Popen(["true"])
    done.wait()
    command = commands[0]
    command[2] = str(done.pid)
    subprocess.run(command, check=False, timeout=60)


def ready(tmp_path: Path, installed: Path, monkeypatch: pytest.MonkeyPatch, marker_for: str) -> SelfUpdater:
    publish(monkeypatch, zipped(tmp_path, "99.0.0"))
    u = updater(installed, opener=str(opener(tmp_path, marker_for)))
    u.start_wait = 2
    u.start_download()
    assert u.wait().phase == "ready"
    return u


def status(support: Path) -> str:
    return (support / "update" / "status").read_text().strip()


def test_successful_update_keeps_one_previous_version_then_goes_back(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (support / "settings.json").write_text('{"a": 1}')
    u = ready(tmp_path, installed, monkeypatch, "99.0.0")
    fake_app(u._kept(), "0.0.1")  # the version kept by an earlier update
    exchange(u, "install")
    assert status(support) == "ok"
    assert version_of(installed) == "99.0.0"
    assert u.previous() is not None and u.previous()[0] == __version__  # type: ignore[index]
    assert not u._side().joinpath("old.app").exists()

    # Back by the button: today's settings stay.
    (support / "settings.json").write_text('{"a": 2}')
    u.quitting = False
    u.system.opener = str(opener(tmp_path, __version__))
    exchange(u, "rollback")
    assert status(support) == "ok" and version_of(installed) == __version__
    assert (support / "settings.json").read_text() == '{"a": 2}'
    assert u.previous() is None


def test_a_version_that_does_not_start_is_rolled_back_with_its_settings(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (support / "settings.json").write_text('{"a": 1}')
    u = ready(tmp_path, installed, monkeypatch, "nobody")
    fake_app(u._kept(), "0.0.1")
    commands: list[list[str]] = []
    u._spawn = commands.append  # type: ignore[method-assign]
    u.install()
    done = subprocess.Popen(["true"])
    done.wait()
    commands[0][2] = str(done.pid)
    process = subprocess.Popen(commands[0])
    while not (tmp_path / "opened").exists():
        time.sleep(0.1)
    (support / "settings.json").write_text('{"a": "changed by the new version"}')
    process.wait(timeout=60)
    assert status(support) == "rolled_back"
    assert version_of(installed) == __version__
    assert (support / "settings.json").read_text() == '{"a": 1}'
    assert (tmp_path / "opened").read_text().split() == ["99.0.0", __version__]  # no loop
    assert version_of(u._kept()) == "0.0.1"  # replaced only after a successful start
    stuck = int((tmp_path / "stuck-99.0.0").read_text())
    time.sleep(0.5)
    assert not Path(f"/proc/{stuck}/cmdline").exists() or not Path(f"/proc/{stuck}/cmdline").read_bytes()
    with contextlib.suppress(ProcessLookupError):  # cleanup of the restored app's stand-in
        os.kill(int((tmp_path / f"stuck-{__version__}").read_text()), 9)
    outcome = u.outcome()
    assert outcome is not None and outcome.outcome == "rolled_back" and u.failed_version() == "99.0.0"
    u.dismiss()
    assert u.outcome() is None and u.failed_version() == "99.0.0"


def test_a_failure_in_the_middle_of_the_exchange_restores_the_app(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    u = ready(tmp_path, installed, monkeypatch, "99.0.0")
    commands: list[list[str]] = []
    u._spawn = commands.append  # type: ignore[method-assign]
    u.install()
    shutil.rmtree(staged(installed))  # the second rename fails
    done = subprocess.Popen(["true"])
    done.wait()
    commands[0][2] = str(done.pid)
    subprocess.run(commands[0], check=False, timeout=60)
    assert status(support) == "refused" and version_of(installed) == __version__


def test_an_app_that_does_not_close_is_left_alone(
    tmp_path: Path, support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    u = ready(tmp_path, installed, monkeypatch, "99.0.0")
    commands: list[list[str]] = []
    u._spawn = commands.append  # type: ignore[method-assign]
    u.install()
    commands[0][10] = "1"  # seconds to wait for the exit
    subprocess.run(commands[0], check=False, timeout=60)  # its pid is this test: still running
    assert status(support) == "aborted" and version_of(installed) == __version__
    assert version_of(staged(installed)) == "99.0.0"


def test_the_start_marker_is_only_written_by_the_expected_version(support: Path, installed: Path) -> None:
    u = updater(installed)
    (support / "update").mkdir()
    state = {"id": "abc", "kind": "update", "version": "99.0.0", "previous": __version__, "seen": False}
    (support / "update" / "state.json").write_text(json.dumps(state))
    u.mark_started()
    assert not (support / "update" / "started-abc.json").exists()
    (support / "update" / "state.json").write_text(json.dumps(state | {"version": __version__}))
    u.mark_started()
    assert (support / "update" / "started-abc.json").exists()
    assert u.outcome() is not None and u.outcome().outcome == "updated"  # type: ignore[union-attr]


def test_routes(support: Path, installed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline.app.server import AppContext, create_app

    info = updates.UpdateInfo(current=__version__, latest="99.0.0", available=True, notes="Notes")
    calls: list[int] = []
    monkeypatch.setattr(updates, "check_for_update", lambda *a, **k: calls.append(1) or info)
    system = System(app=None)
    app = create_app(AppContext(token="t", update_system=system))
    client = TestClient(app, base_url="http://127.0.0.1", headers={"X-Video-Gen-Token": "t"})
    body = client.get("/api/update").json()
    assert body["can_install"] is False and "application installée" in body["reason"]
    client.get("/api/update")
    assert len(calls) == 1  # asked once when the app opens
    client.post("/api/update/check")
    assert len(calls) == 2
    for route in ("download", "install", "rollback"):
        assert client.post(f"/api/update/{route}").status_code == 422
    assert client.post("/api/update/install", headers={"X-Video-Gen-Token": "no"}).status_code == 401
    assert client.post("/api/update/install", headers={"Origin": "http://evil.example"}).status_code == 403
    app.state.updater.quitting = True
    assert client.post("/api/app/open", json={}).status_code == 409


def test_an_older_version_reads_settings_written_by_a_newer_one(tmp_path: Path) -> None:
    from video_pipeline.core.config import load_app_settings

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"a_setting_of_tomorrow": True, "voice": {"of_tomorrow": 1}}))
    load_app_settings(path)


def test_release_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        status_code = 200

        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {
                "tag_name": "v99.0.0",
                "html_url": "https://example.invalid",
                "body": "Application Mac (Intel). Installez…\n\nVersion non testée.\n- neuf",
                "assets": [
                    {"name": "other.zip", "size": 1},
                    {
                        "name": "Video-Generator-99.0.0-mac-intel.zip",
                        "size": 7,
                        "digest": "sha256:ABC",
                        "browser_download_url": "https://example.invalid/z",
                    },
                ],
            }

    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: Response())
    info, asset = updates.latest_release("1.0.0")
    assert info.size == 7 and info.untested and info.notes == "Version non testée.\n- neuf"
    assert asset == updates.Asset("https://example.invalid/z", 7, "abc")
