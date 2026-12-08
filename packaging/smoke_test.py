"""Smoke test of the built app, run by the release workflow (no window, no network, no key).

    python packaging/smoke_test.py "dist/Video Generator.app"

1. The bundle holds neither .env nor settings.yaml, and holds ffmpeg/ffprobe (with libass).
2. The server starts headless and answers /api/health; /api/app needs the token.
3. The worker mode of the same executable answers ``status --json`` on an example run.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def fail(message: str) -> None:
    print(f"ÉCHEC : {message}", file=sys.stderr)
    sys.exit(1)


def main(app: Path) -> None:
    executable = app / "Contents" / "MacOS" / "Video Generator"
    if not executable.is_file():
        fail(f"exécutable introuvable : {executable}")

    forbidden = [p for p in app.rglob("*") if p.name in (".env", "settings.yaml")]
    if forbidden:
        fail(f"fichiers interdits dans l'app : {forbidden}")
    ffmpeg = next(iter(app.rglob("bin/ffmpeg")), None)
    ffprobe = next(iter(app.rglob("bin/ffprobe")), None)
    if ffmpeg is None or ffprobe is None:
        fail("ffmpeg ou ffprobe absent de l'app")
    filters = subprocess.run([str(ffmpeg), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    if not any(line.split()[1:2] == ["ass"] for line in filters.splitlines() if line.strip()):
        fail("ffmpeg embarqué sans libass")
    print(f"OK : bundle propre, {ffmpeg} avec libass")

    with tempfile.TemporaryDirectory() as tmp:
        env = os.environ | {"VIDEO_GEN_APP_SUPPORT": f"{tmp}/support", "VIDEO_GEN_DATA": f"{tmp}/work"}
        for name in ("PATH",):
            env[name] = "/usr/bin:/bin"  # like an app opened from the Finder: no ffmpeg on the PATH

        server = subprocess.Popen([str(executable), "app", "--headless"], stdout=subprocess.PIPE, env=env, text=True)
        try:
            assert server.stdout is not None
            line = server.stdout.readline()
            if not line:
                fail("le serveur n'a rien affiché")
            info = json.loads(line)
            for _ in range(50):
                try:
                    with urllib.request.urlopen(f"{info['url']}/api/health", timeout=2) as response:
                        health = json.load(response)
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                fail("/api/health ne répond pas")
            if not health.get("ok"):
                fail(f"/api/health : {health}")
            try:
                urllib.request.urlopen(f"{info['url']}/api/app", timeout=2)
                fail("/api/app accessible sans jeton")
            except urllib.error.HTTPError as e:
                if e.code != 401:
                    fail(f"/api/app sans jeton : {e.code}")
            request = urllib.request.Request(f"{info['url']}/api/install", headers={"X-Video-Gen-Token": info["token"]})
            with urllib.request.urlopen(request, timeout=30) as response:
                checks = {c["id"]: c for c in json.load(response)}
            for tool in ("ffmpeg", "ffprobe", "libass"):
                if checks[tool]["level"] != "ok":
                    fail(f"état de l'installation : {checks[tool]}")
            print(f"OK : serveur {health['version']} sur {info['url']}, outils trouvés sans PATH")
        finally:
            server.terminate()
            server.wait(timeout=10)

        run = Path(tmp) / "work" / "output" / "20261208_120000_exemple"
        run.mkdir(parents=True)
        (run / "manifest.json").write_text(json.dumps({"topic": "Exemple"}), encoding="utf-8")
        settings = Path(tmp) / "settings.json"
        settings.write_text("{}", encoding="utf-8")
        result = subprocess.run(
            [str(executable), "worker", "--settings-json", str(settings), "status", str(run), "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        lines = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        if result.returncode != 0 or not lines or lines[-1].get("type") != "result":
            fail(f"worker status : code {result.returncode}, sortie {result.stdout[-500:]} {result.stderr[-500:]}")
        if lines[-1]["data"]["topic"] != "Exemple":
            fail(f"worker status : {lines[-1]}")
        print("OK : mode worker de l'exécutable gelé")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
