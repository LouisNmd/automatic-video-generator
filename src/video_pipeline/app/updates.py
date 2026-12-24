"""Is a newer version published? (latest GitHub Release of the public repository, no token)

One request when the app opens and one per click. Installing it is :mod:`.self_update`'s job.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import requests
from loguru import logger
from pydantic import BaseModel

from .. import __version__
from ..core.config import resource_path

REPOSITORY = "LouisNmd/automatic-video-generator"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
#: Bundled only in the app built for the end-to-end update test (never by the release workflow): the address of a
#: local server standing for GitHub. No environment variable nor setting can redirect a published app.
TEST_FEED = "update_test.json"
UNTESTED = "non testée"


class UpdateInfo(BaseModel):
    current: str
    latest: str | None = None
    available: bool = False
    url: str | None = None
    #: Why the check could not be made (offline, rate limit…); the app just shows nothing then.
    error: str | None = None
    #: Size of the download, in bytes.
    size: int | None = None
    #: Release notes, plain text.
    notes: str = ""
    #: The release was built without the smoke test.
    untested: bool = False
    #: False when this app cannot replace itself; ``reason`` says why, in French.
    can_install: bool = False
    reason: str | None = None


@dataclass(frozen=True)
class Asset:
    url: str
    size: int
    #: Lower-case hexadecimal SHA-256, or "" when GitHub gives none.
    sha256: str


def asset_name(version: str) -> str:
    return f"Video-Generator-{version}-mac-intel.zip"


def feed() -> str:
    path = resource_path(TEST_FEED)
    if path.is_file():
        return str(json.loads(path.read_text(encoding="utf-8"))["url"])
    return RELEASES_API


def parse_version(text: str) -> tuple[int, ...]:
    """``v1.2.3`` → ``(1, 2, 3)``; anything after the numbers (``-beta``) is ignored."""
    match = re.match(r"v?(\d+(?:\.\d+)*)", text.strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def clean_notes(body: str) -> str:
    """The notes without the manual installation paragraph the release workflow puts first."""
    kept = [line for line in body.replace("\r", "").split("\n") if not line.startswith("Application Mac (Intel).")]
    return "\n".join(kept).strip()


def latest_release(current: str = __version__, timeout: float = 5.0) -> tuple[UpdateInfo, Asset | None]:
    """The latest release and the file to download for it (None when the release does not have it)."""
    info = UpdateInfo(current=current)
    try:
        response = requests.get(feed(), timeout=timeout, headers={"Accept": "application/vnd.github+json"})
        if response.status_code == 404:
            return info, None  # no release yet
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.debug(f"Vérification de mise à jour impossible : {e}")
        info.error = "vérification impossible (hors ligne ?)"
        return info, None
    tag = str(data.get("tag_name") or "")
    info.latest = tag.lstrip("v") or None
    info.url = data.get("html_url")
    info.available = bool(tag) and newer(tag, current)
    body = str(data.get("body") or "")
    info.notes, info.untested = clean_notes(body), UNTESTED in body
    asset = None
    for entry in data.get("assets") or []:
        if info.latest and entry.get("name") == asset_name(info.latest):
            digest = str(entry.get("digest") or "")
            asset = Asset(
                url=str(entry.get("browser_download_url") or ""),
                size=int(entry.get("size") or 0),
                sha256=digest.removeprefix("sha256:").lower() if digest.startswith("sha256:") else "",
            )
            info.size = asset.size
    return info, asset


def check_for_update(current: str = __version__, timeout: float = 5.0) -> UpdateInfo:
    return latest_release(current, timeout)[0]
