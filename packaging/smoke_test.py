"""Smoke test of the built app, run by the release workflow (no window, no network, no key).

    python packaging/smoke_test.py "dist/Video Generator.app"

0. No binary in the bundle needs a newer macOS than LSMinimumSystemVersion (15.0: raised by Louis for the
   2D engine, see CLAUDE.md §1).
1. The bundle holds neither .env nor settings.yaml, and holds ffmpeg/ffprobe (with libass).
2. The server starts headless and answers /api/health; /api/app needs the token.
3. The worker mode of the same executable answers ``status --json`` on an example run.
4. The 2D engine (NumPy, OpenCV, FFmpeg through the standard input) renders one second of a synthetic
   layer from the frozen app (#177): the duration and peak memory are printed.
"""

from __future__ import annotations

import json
import os
import plistlib
import struct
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


LC_VERSION_MIN_MACOSX = 0x24
LC_BUILD_VERSION = 0x32
FAT_MAGICS = {0xCAFEBABE: False, 0xCAFEBABF: True}  # universal binaries (32- / 64-bit offsets), big endian
CPU_TYPE_X86_64 = 0x01000007


def _version(packed: int) -> tuple[int, int]:
    return packed >> 16, (packed >> 8) & 0xFF


def _slice_min_macos(data: bytes, offset: int) -> tuple[int, int] | None:
    """Minimum macOS of one thin Mach-O slice (64-bit little endian), from its load commands."""
    if data[offset : offset + 4] != b"\xcf\xfa\xed\xfe":
        return None
    ncmds = struct.unpack_from("<I", data, offset + 16)[0]
    pos = offset + 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, pos)
        if cmd == LC_BUILD_VERSION:
            return _version(struct.unpack_from("<I", data, pos + 12)[0])
        if cmd == LC_VERSION_MIN_MACOSX:
            return _version(struct.unpack_from("<I", data, pos + 8)[0])
        pos += size
    return None


def min_macos(path: Path) -> tuple[int, int] | None:
    """Minimum macOS a Mach-O file needs on Intel (its x86_64 slice), or None if it is not Mach-O."""
    with path.open("rb") as f:
        data = f.read()
    if len(data) < 32:
        return None
    magic = struct.unpack_from(">I", data, 0)[0]
    if magic in FAT_MAGICS:
        wide = FAT_MAGICS[magic]
        count = struct.unpack_from(">I", data, 4)[0]
        entry = 32 if wide else 20
        for i in range(count):
            base = 8 + i * entry
            cputype = struct.unpack_from(">I", data, base)[0]
            offset = struct.unpack_from(">Q" if wide else ">I", data, base + 8)[0]
            if cputype == CPU_TYPE_X86_64:
                return _slice_min_macos(data, offset)
        return None
    return _slice_min_macos(data, 0)


def check_min_macos(app: Path) -> None:
    """Fail if a bundled binary needs a newer macOS than the one the app declares."""
    plist = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    declared = tuple(int(x) for x in plist["LSMinimumSystemVersion"].split(".")[:2])
    if declared > (15, 0):
        fail(f"LSMinimumSystemVersion {plist['LSMinimumSystemVersion']} : le plancher décidé est macOS 15")
    too_new = []
    for path in app.rglob("*"):
        if path.is_file() and not path.is_symlink():
            needed = min_macos(path)
            if needed is not None and needed > declared:
                too_new.append(f"{path.relative_to(app)} (macOS {needed[0]}.{needed[1]})")
    if too_new:
        fail("binaires qui exigent un macOS plus récent que l'app : " + ", ".join(sorted(too_new)[:20]))
    print(f"OK : aucun binaire n'exige plus que macOS {declared[0]}.{declared[1]}")


def check_icon(app: Path) -> None:
    """The bundle shows the icon of the repository in the Dock and the Finder (#367)."""
    name = plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleIconFile")
    if not name:
        fail("CFBundleIconFile absent d'Info.plist")
    bundled = app / "Contents" / "Resources" / (name if name.endswith(".icns") else f"{name}.icns")
    source = Path(__file__).resolve().parents[1] / "assets" / "icon" / "icon.icns"
    if not bundled.is_file() or bundled.read_bytes() != source.read_bytes():
        fail(f"icône absente ou différente de celle du dépôt : {bundled}")
    print("OK : icône de l'app")


def check_key_word_font(ffmpeg: Path, app: Path) -> None:
    """libass picks Playball in the bundled fonts, instead of silently drawing the key word with another font."""
    fonts = next(iter(app.rglob("Playball-Regular.ttf"))).parent
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "font.ass").write_text(
            "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
            "Style: Default,Playball,40\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n"
            "Dialogue: 0,0:00:00.00,0:00:01.00,Default,mot\n",
            encoding="utf-8",
        )
        command = [str(ffmpeg), "-hide_banner", "-loglevel", "verbose", "-f", "lavfi", "-i", "color=s=320x240:d=0.1"]
        command += ["-vf", f"ass=font.ass:fontsdir='{fonts}'", "-f", "null", "-"]
        log = subprocess.run(command, cwd=tmp, capture_output=True, text=True).stderr
    if not any("fontselect" in line and "-> Playball" in line for line in log.splitlines()):
        fail("libass ne trouve pas la police Playball de l'app")
    print("OK : police du mot clé")


def main(app: Path) -> None:
    app = app.resolve()  # ffmpeg is also run from another folder, where a relative path leads nowhere
    executable = app / "Contents" / "MacOS" / "Video Generator"
    if not executable.is_file():
        fail(f"exécutable introuvable : {executable}")
    check_min_macos(app)
    check_icon(app)

    forbidden = [p for p in app.rglob("*") if p.name in (".env", "settings.yaml")]
    if forbidden:
        fail(f"fichiers interdits dans l'app : {forbidden}")
    for font in ("TitanOne-Regular.ttf", "Montserrat-ExtraBold.ttf", "Playball-Regular.ttf"):
        if not next(iter(app.rglob(font)), None):
            fail(f"police des sous-titres absente de l'app : {font}")
    ffmpeg = next(iter(app.rglob("bin/ffmpeg")), None)
    ffprobe = next(iter(app.rglob("bin/ffprobe")), None)
    if ffmpeg is None or ffprobe is None:
        fail("ffmpeg ou ffprobe absent de l'app")
    filters = subprocess.run([str(ffmpeg), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    if not any(line.split()[1:2] == ["ass"] for line in filters.splitlines() if line.strip()):
        fail("ffmpeg embarqué sans libass")
    print(f"OK : bundle propre, {ffmpeg} avec libass")
    check_key_word_font(ffmpeg, app)

    with tempfile.TemporaryDirectory() as tmp:
        env = os.environ | {"VIDEO_GEN_APP_SUPPORT": f"{tmp}/support", "VIDEO_GEN_DATA": f"{tmp}/work"}
        # The models of the parallax (#422) are not in the app: put where the app would have downloaded them.
        if source := os.environ.get("SMOKE_MODELS"):
            modeles = Path(tmp) / "support" / "modeles"
            modeles.mkdir(parents=True)
            for model in Path(source).glob("*.onnx"):
                (modeles / model.name).symlink_to(model.resolve())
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
            # Asks the real keychain whether an entry exists, without reading it (#419): nothing on a clean machine.
            token = {"X-Video-Gen-Token": info["token"]}
            request = urllib.request.Request(f"{info['url']}/api/keychain", headers=token)
            with urllib.request.urlopen(request, timeout=30) as response:
                keychain = json.load(response)
            if keychain["notice"] or keychain["error"]:
                fail(f"trousseau d'une installation neuve : {keychain}")
            # An update waits for this marker before dropping the previous version (#366).
            update = Path(tmp) / "support" / "update"
            update.mkdir(parents=True, exist_ok=True)
            state = {"id": "smoke", "kind": "update", "version": health["version"], "previous": "0", "seen": False}
            (update / "state.json").write_text(json.dumps(state), encoding="utf-8")
            request = urllib.request.Request(
                f"{info['url']}/api/update/started", data=b"{}", headers={"X-Video-Gen-Token": info["token"]}
            )
            urllib.request.urlopen(request, timeout=10).close()
            if not (update / "started-smoke.json").is_file():
                fail("l'app démarrée n'a pas écrit son marqueur de démarrage")
            if next(iter(app.rglob("swap.sh")), None) is None:
                fail("script de remplacement absent de l'app")
            if next(iter(app.rglob("update_test.json")), None) is not None:
                fail("réglage de test de la mise à jour présent dans l'app")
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

        motion = subprocess.run(
            [str(executable), "worker", "--settings-json", str(settings), "motion-check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
        )
        lines = [json.loads(line) for line in motion.stdout.splitlines() if line.strip()]
        if motion.returncode != 0 or not lines or lines[-1].get("type") != "result":
            fail(
                f"worker motion-check : code {motion.returncode}, sortie {motion.stdout[-500:]} {motion.stderr[-500:]}"
            )
        data = lines[-1]["data"]
        if data["frames"] < 1 or data["bytes"] < 1000:
            fail(f"rendu de diagnostic vide : {data}")
        if not data["depth"]:
            fail("l'app ne sait pas charger les modèles de parallaxe (#422)")
        print(
            f"OK : moteur 2D (NumPy {data['numpy']}, OpenCV {data['opencv']}) : {data['frames']} images en "
            f"{data['size']}, {data['seconds']} s, mémoire maximale {data['peak_memory_mb']} Mo"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
