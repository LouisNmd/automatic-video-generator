"""End-to-end update between built apps, on a macOS CI runner only (.github/workflows/update-e2e.yml).

    python packaging/update_e2e.py OLD.app NEW.app BROKEN.app

A local server stands for GitHub (OLD and NEW are built with its address, see the spec). Three exchanges with the real
``ditto``, ``codesign``, ``/bin/sh`` script and ``open``: update to NEW, whose window must write its start marker;
update to BROKEN, which never does and must be rolled back; then « Revenir à la version précédente » back to OLD.
It uses the real Application Support folder, hence CI only.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8765
SUPPORT = Path.home() / "Library" / "Application Support" / "Video Generator"


def fail(message: str) -> None:
    log = SUPPORT / "update" / "update.log"
    if log.is_file():
        print(log.read_text(encoding="utf-8"), file=sys.stderr)
    print(f"ÉCHEC : {message}", file=sys.stderr)
    sys.exit(1)


def version(app: Path) -> str:
    return str(plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"])


def publish(folder: Path, app: Path) -> None:
    """What GitHub's ``releases/latest`` answers for ``app``."""
    number = version(app)
    name = f"Video-Generator-{number}-mac-intel.zip"
    subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(app), str(folder / name)], check=True)
    data = (folder / name).read_bytes()
    release = {
        "tag_name": f"v{number}",
        "body": "Test de bout en bout",
        "assets": [
            {
                "name": name,
                "size": len(data),
                "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                "browser_download_url": f"http://127.0.0.1:{PORT}/{name}",
            }
        ],
    }
    (folder / "latest").write_text(json.dumps(release), encoding="utf-8")


def pids() -> list[str]:
    return subprocess.run(["pgrep", "-x", "Video Generator"], capture_output=True, text=True).stdout.split()


def close_windows() -> None:
    """The instances of the app (a CI runner has no other)."""
    subprocess.run(["pkill", "-x", "Video Generator"], check=False)
    time.sleep(3)


def exchange(app: Path, action: str, expected_status: str, expected_version: str) -> None:
    close_windows()
    server = subprocess.Popen(
        [str(app / "Contents" / "MacOS" / "Video Generator"), "app", "--headless"], stdout=subprocess.PIPE, text=True
    )
    assert server.stdout is not None
    info = json.loads(server.stdout.readline())

    def call(path: str, post: bool = True) -> dict[str, object]:
        request = urllib.request.Request(
            f"{info['url']}{path}",
            data=b"{}" if post else None,
            headers={"X-Video-Gen-Token": info["token"], "Content-Type": "application/json"},
        )
        for _ in range(50):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    return dict(json.load(response))
            except urllib.error.HTTPError as e:
                fail(f"{path} : {e.code} {e.read().decode()}")
            except OSError:
                time.sleep(0.2)
        fail(f"{path} : pas de réponse")
        return {}

    if action == "update":
        call("/api/update/download")
        for _ in range(600):
            progress = call("/api/update/progress", post=False)
            if progress["phase"] in ("ready", "error"):
                break
            time.sleep(0.5)
        if progress["phase"] != "ready":
            fail(f"téléchargement : {progress}")
        call("/api/update/install")
    else:
        call("/api/update/rollback")
    server.wait(timeout=60)  # the app closes by itself

    status = SUPPORT / "update" / "status"
    for _ in range(240):
        if status.is_file():
            break
        time.sleep(1)
    result = status.read_text().strip() if status.is_file() else "aucun"
    if result != expected_status or version(app) != expected_version:
        fail(f"{action} : statut {result}, version {version(app)} (attendu {expected_status}, {expected_version})")
    time.sleep(5)
    if len(pids()) != 1:  # reopened, and the version that did not start is gone
        subprocess.run(["ps", "-axo", "pid,etime,command"], check=False)
        fail(f"{action} : {len(pids())} processus de l'app au lieu d'un")
    print(f"OK : {action} → {result}, version {version(app)}, rouverte")


def main(old: Path, new: Path, broken: Path) -> None:
    if not os.getenv("CI"):
        sys.exit("Réservé à la CI : ce test écrit dans le dossier de l'application.")
    with tempfile.TemporaryDirectory() as tmp:
        releases = Path(tmp).resolve() / "releases"
        releases.mkdir()
        app = Path(tmp).resolve() / "Apps d'été" / "Video Generator.app"
        app.parent.mkdir()
        subprocess.run(["/usr/bin/ditto", str(old), str(app)], check=True)
        handler = partial(SimpleHTTPRequestHandler, directory=str(releases))
        http = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            publish(releases, new)
            exchange(app, "update", "ok", version(new))
            publish(releases, broken)
            exchange(app, "update", "rolled_back", version(new))
            exchange(app, "rollback", "ok", version(old))
        finally:
            close_windows()
            http.shutdown()
            shutil.rmtree(app.parent, ignore_errors=True)


if __name__ == "__main__":
    main(*(Path(a).resolve() for a in sys.argv[1:4]))
