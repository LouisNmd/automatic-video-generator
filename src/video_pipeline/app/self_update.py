"""The packaged app replaces itself, on a click only (#366).

Download (HTTPS, size and SHA-256 given by GitHub) → checks on the unpacked app → a detached ``/bin/sh`` script
(:file:`swap.sh`) waits for this process to end, exchanges the two apps by renaming, opens the new one and waits
for its start marker; without it the previous one comes back. Nothing is elevated and no password is asked.

The SHA-256 comes from GitHub like the file: it protects from a damaged download, not from a compromised account.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import requests
from loguru import logger
from pydantic import BaseModel

from .. import __version__
from ..core.config import resource_path
from ..core.files import write_json_atomic
from ..core.run_lock import is_locked
from . import store, updates

BUNDLE_ID = "io.github.louisnmd.videogenerator"
EXIT_WAIT_SECONDS = 60
#: Generous on purpose: the first launch of a new version is slow on a 2017 Mac.
START_WAIT_SECONDS = 120
#: Folder beside the app (same volume, so every exchange is a rename) for the staged and kept versions.
SIDE_FOLDER = ".video-generator-update"
APP_BUNDLE = "Video Generator.app"


class UpdateError(Exception):
    """A refusal or a failure, with a message for the person (French)."""


class Progress(BaseModel):
    phase: Literal["idle", "downloading", "checking", "ready", "error"] = "idle"
    received: int = 0
    total: int = 0
    error: str | None = None
    version: str | None = None


class Outcome(BaseModel):
    """What the last update or rollback gave, shown once after the restart."""

    outcome: Literal["updated", "rolled_back", "restored", "refused", "aborted"]
    version: str
    previous: str


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, timeout=600)


def _unpack(archive: Path, target: Path) -> None:
    # ditto keeps the symbolic links and permissions of the bundle; zipfile loses them.
    result = _run("/usr/bin/ditto", "-x", "-k", str(archive), str(target))
    if result.returncode:
        raise UpdateError(f"Décompression impossible : {result.stderr.strip()[:300]}")


def _signature_ok(app: Path) -> bool:
    return _run("/usr/bin/codesign", "--verify", "--deep", str(app)).returncode == 0


def _quarantined(path: Path) -> bool:
    return _run("/usr/bin/xattr", "-p", "com.apple.quarantine", str(path)).returncode == 0


@dataclass
class System:
    """What depends on macOS (replaced in the tests)."""

    #: The running app bundle; None outside the packaged app.
    app: Path | None
    unpack: Callable[[Path, Path], None] = _unpack
    signature_ok: Callable[[Path], bool] = _signature_ok
    quarantined: Callable[[Path], bool] = _quarantined
    opener: str = "/usr/bin/open"
    macos: str = ""


def current_system() -> System:
    frozen = getattr(sys, "frozen", False)
    app = Path(sys.executable).resolve().parents[2] if frozen else None
    return System(app=app, macos=platform.mac_ver()[0])


def _version_tuple(text: str) -> tuple[int, ...]:
    return updates.parse_version(text or "0")


def read_plist(app: Path) -> dict[str, Any]:
    try:
        data = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError) as e:
        raise UpdateError("L'application téléchargée est illisible.") from e
    return data if isinstance(data, dict) else {}


def folder_size(path: Path) -> int:
    return sum(p.lstat().st_size for p in path.rglob("*") if not p.is_dir() or p.is_symlink())


class SelfUpdater:
    """One per app process."""

    def __init__(
        self,
        system: System,
        running_tasks: Callable[[], int],
        workdir: Callable[[], Path | None],
        start_wait: int = START_WAIT_SECONDS,
    ) -> None:
        self.system = system
        self.running_tasks = running_tasks
        self.workdir = workdir
        self.start_wait = start_wait
        self.progress = Progress()
        #: Asks the window to close (set by the launcher); None = nothing can quit the app.
        self.quit: Callable[[], None] | None = None
        self.quitting = False
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._staged: tuple[str, Path] | None = None

    # ------------------------------------------------------------- places

    @property
    def folder(self) -> Path:
        return store.support_dir() / "update"

    @property
    def log_path(self) -> Path:
        return self.folder / "update.log"

    def _side(self) -> Path:
        assert self.system.app is not None
        return self.system.app.parent / SIDE_FOLDER

    def _kept(self) -> Path:
        return self._side() / "previous" / APP_BUNDLE

    def log(self, message: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")

    # ------------------------------------------------------------- conditions

    def unavailable(self) -> str | None:
        """Why this app can never replace itself where it is (French), or None."""
        app = self.system.app
        if app is None:
            return "La mise à jour depuis l'app n'existe que dans l'application installée."
        if "AppTranslocation" in str(app) or not os.access(app.parent, os.W_OK) or not os.access(app, os.W_OK):
            return "L'app ne peut pas se modifier ici : glissez l'app dans Applications, puis rouvrez-la."
        return None

    def check_ready(self) -> None:
        """Raises :class:`UpdateError` when the app may not be closed now."""
        reason = self.unavailable()
        if reason:
            raise UpdateError(reason)
        if self.running_tasks():
            raise UpdateError("Une tâche est en cours : attendez sa fin avant de mettre à jour.")
        workdir = self.workdir()
        output = workdir / "output" if workdir else None
        if output and output.is_dir():
            for run in output.iterdir():
                if run.is_dir() and is_locked(run):
                    raise UpdateError(f"Une commande travaille sur la vidéo « {run.name} » : attendez sa fin.")

    def previous(self) -> tuple[str, int] | None:
        """Version and size of the kept app, or None."""
        if self.system.app is None or not self._kept().is_dir():
            return None
        try:
            version = str(read_plist(self._kept()).get("CFBundleShortVersionString") or "")
        except UpdateError:
            return None
        return (version, folder_size(self._kept())) if version else None

    # ------------------------------------------------------------- download

    def start_download(self) -> Progress:
        if self._thread and self._thread.is_alive():
            return self.progress
        self.check_ready()
        info, asset = updates.latest_release()
        if not info.available or info.latest is None:
            raise UpdateError(info.error or "Aucune nouvelle version à installer.")
        if asset is None or not asset.url or not asset.size:
            raise UpdateError(f"La version {info.latest} n'a pas de fichier à installer : utilisez le lien manuel.")
        if not asset.sha256:
            raise UpdateError("GitHub ne donne pas l'empreinte du fichier : installez-le à la main.")
        local_test = updates.feed() != updates.RELEASES_API
        if not (asset.url.startswith("https://") or (local_test and asset.url.startswith("http://127.0.0.1"))):
            raise UpdateError("Adresse de téléchargement refusée (HTTPS obligatoire).")
        self._cancel.clear()
        self._staged = None
        self.progress = Progress(phase="downloading", total=asset.size, version=info.latest)
        self._thread = threading.Thread(target=self._download, args=(info.latest, asset), daemon=True)
        self._thread.start()
        return self.progress

    def cancel(self) -> None:
        self._cancel.set()
        if self._thread:
            self._thread.join(timeout=30)
        self._discard()
        self.progress = Progress()

    def wait(self, timeout: float = 30) -> Progress:
        if self._thread:
            self._thread.join(timeout)
        return self.progress

    def _discard(self) -> None:
        shutil.rmtree(self.folder / "download", ignore_errors=True)
        if self.system.app is not None:
            shutil.rmtree(self._side() / "new", ignore_errors=True)
        self._staged = None

    def _room(self, size: int) -> None:
        """Zip, unpacked app and kept version: four times the zip is a safe margin on both volumes."""
        assert self.system.app is not None
        for place in (self.folder, self.system.app.parent):
            if shutil.disk_usage(place).free < size * 4:
                raise UpdateError(f"Pas assez d'espace disque : il faut environ {size * 4 // 1_000_000} Mo libres.")

    def _download(self, version: str, asset: updates.Asset) -> None:
        try:
            self._discard()
            download = self.folder / "download"
            download.mkdir(parents=True, exist_ok=True)
            self._room(asset.size)
            archive = download / updates.asset_name(version)
            digest = hashlib.sha256()
            received = 0
            with requests.get(asset.url, stream=True, timeout=60) as response:
                response.raise_for_status()
                with archive.open("wb") as handle:
                    for block in response.iter_content(1 << 20):
                        if self._cancel.is_set():
                            return
                        handle.write(block)
                        digest.update(block)
                        received += len(block)
                        if received > asset.size:
                            break
                        self.progress = self.progress.model_copy(update={"received": received})
            self.progress = self.progress.model_copy(update={"phase": "checking"})
            if received != asset.size or digest.hexdigest() != asset.sha256:
                raise UpdateError("Le fichier téléchargé ne correspond pas à celui publié : rien n'a été modifié.")
            staged = self._prepare(archive, version)
            if self._cancel.is_set():
                return
            self._staged = (version, staged)
            self.progress = self.progress.model_copy(update={"phase": "ready"})
            self.log(f"version {version} téléchargée et vérifiée")
        except (UpdateError, requests.RequestException, OSError, subprocess.SubprocessError) as e:
            message = str(e) if isinstance(e, UpdateError) else f"Téléchargement impossible : {e}"
            self.log(message)
            logger.warning(message)
            self._discard()
            self.progress = Progress(phase="error", error=message, version=version)
        finally:
            shutil.rmtree(self.folder / "download", ignore_errors=True)
            if self._cancel.is_set():
                self._discard()

    def _prepare(self, archive: Path, version: str) -> Path:
        """Unpack beside the app and check what came out."""
        if self.system.quarantined(archive):
            raise UpdateError("macOS a mis le fichier en quarantaine : installez cette version à la main.")
        target = self._side() / "new"
        target.mkdir(parents=True, exist_ok=True)
        self.system.unpack(archive, target)
        app = target / APP_BUNDLE
        plist = read_plist(app)
        if plist.get("CFBundleIdentifier") != BUNDLE_ID:
            raise UpdateError("Le fichier téléchargé n'est pas Video Generator.")
        if plist.get("CFBundleShortVersionString") != version:
            raise UpdateError(f"Le fichier téléchargé n'est pas la version {version}.")
        needed = str(plist.get("LSMinimumSystemVersion") or "0")
        if self.system.macos and _version_tuple(needed) > _version_tuple(self.system.macos):
            raise UpdateError(f"La version {version} demande macOS {needed} : ce Mac a macOS {self.system.macos}.")
        if self.system.quarantined(app):
            raise UpdateError("macOS a mis l'application en quarantaine : installez cette version à la main.")
        if not self.system.signature_ok(app):
            raise UpdateError("La signature de l'application téléchargée n'est pas valide.")
        return app

    # ------------------------------------------------------------- exchange

    def install(self) -> None:
        """Start the exchange script and close the app. The conditions are checked again."""
        self.check_ready()
        if self._staged is None or not self._staged[1].is_dir():
            raise UpdateError("Aucune version téléchargée à installer.")
        version, staged = self._staged
        backup = self.folder / "backup"
        shutil.rmtree(backup, ignore_errors=True)
        backup.mkdir(parents=True)
        for name in (store.SETTINGS, store.APP_CONFIG):
            if (store.support_dir() / name).is_file():
                shutil.copy2(store.support_dir() / name, backup / name)
        self._exchange(staged, version, "update", str(backup))

    def rollback(self) -> None:
        """Back to the kept version, with today's settings."""
        self.check_ready()
        kept = self.previous()
        if kept is None:
            raise UpdateError("Aucune version précédente gardée.")
        # No settings backup: the version left is dropped, and today's settings stay.
        self._exchange(self._kept(), kept[0], "rollback", "")

    def _exchange(self, staged: Path, version: str, kind: str, backup: str) -> None:
        assert self.system.app is not None
        ident = uuid.uuid4().hex
        self._kept().parent.mkdir(parents=True, exist_ok=True)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "status").unlink(missing_ok=True)
        for old in self.folder.glob("started-*.json"):
            old.unlink()
        state = {"id": ident, "kind": kind, "version": version, "previous": __version__, "seen": False}
        write_json_atomic(self.folder / "state.json", state, newline=True, make_parents=True)
        # Copied out of the app: the app it lives in is about to move.
        script = self.folder / "swap.sh"
        shutil.copyfile(resource_path("src/video_pipeline/app/swap.sh"), script)
        arguments = [
            os.getpid(),
            self.system.app,
            staged,
            self._kept(),
            self._side() / "old.app",
            self.folder / f"started-{ident}.json",
            self.folder / "status",
            self.log_path,
            EXIT_WAIT_SECONDS,
            self.start_wait,
            backup,
            store.support_dir(),
            self.system.opener,
        ]
        self.log(f"{kind} : {__version__} → {version}")
        self._spawn(["/bin/sh", str(script), *[str(a) for a in arguments]])
        self.quitting = True
        # The script gives up after EXIT_WAIT_SECONDS: an app that did not close is then usable again.
        reset = threading.Timer(EXIT_WAIT_SECONDS + 5, setattr, (self, "quitting", False))
        reset.daemon = True
        reset.start()
        if self.quit is not None:
            threading.Timer(1.0, self.quit).start()

    def _spawn(self, command: list[str]) -> None:
        subprocess.Popen(
            command,
            start_new_session=True,
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # ------------------------------------------------------------- after the restart

    def _state(self) -> dict[str, Any] | None:
        try:
            data = json.loads((self.folder / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def mark_started(self) -> None:
        """The window has loaded the page: the proof the exchange script waits for."""
        state = self._state()
        if state and state.get("version") == __version__ and not (self.folder / "status").exists():
            marker = self.folder / f"started-{state['id']}.json"
            write_json_atomic(marker, {"version": __version__, "id": state["id"]}, newline=True, make_parents=True)

    def failed_version(self) -> str | None:
        """The last version that did not start: not offered again as if nothing had happened."""
        state = self._state()
        try:
            status = (self.folder / "status").read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if state and status == "rolled_back" and state.get("kind") == "update":
            return str(state.get("version"))
        return None

    def outcome(self) -> Outcome | None:
        state = self._state()
        if not state or state.get("seen"):
            return None
        try:
            status = (self.folder / "status").read_text(encoding="utf-8").strip()
        except OSError:
            status = ""
        version, previous = str(state.get("version")), str(state.get("previous"))
        if status == "rolled_back":
            result: str = "rolled_back"
        elif status in ("refused", "aborted"):
            result = status
        elif version == __version__:
            result = "restored" if state.get("kind") == "rollback" else "updated"
        else:
            return None  # the exchange is still going on
        return Outcome.model_validate({"outcome": result, "version": version, "previous": previous})

    def dismiss(self) -> None:
        state = self._state()
        if state:
            state["seen"] = True
            write_json_atomic(self.folder / "state.json", state, newline=True, make_parents=True)

    def log_tail(self, lines: int = 30) -> list[str]:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        except OSError:
            return []
