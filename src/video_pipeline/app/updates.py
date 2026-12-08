"""Is a newer version published? (latest GitHub Release of the public repository, no token)

Only a banner with the download link: the app never replaces itself.
"""

from __future__ import annotations

import re

import requests
from loguru import logger
from pydantic import BaseModel

from .. import __version__

REPOSITORY = "LouisNmd/automatic-video-generator"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"


class UpdateInfo(BaseModel):
    current: str
    latest: str | None = None
    available: bool = False
    url: str | None = None
    #: Why the check could not be made (offline, rate limit…); the app just shows nothing then.
    error: str | None = None


def parse_version(text: str) -> tuple[int, ...]:
    """``v1.2.3`` → ``(1, 2, 3)``; anything after the numbers (``-beta``) is ignored."""
    match = re.match(r"v?(\d+(?:\.\d+)*)", text.strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def check_for_update(current: str = __version__, timeout: float = 5.0) -> UpdateInfo:
    info = UpdateInfo(current=current)
    try:
        response = requests.get(RELEASES_API, timeout=timeout, headers={"Accept": "application/vnd.github+json"})
        if response.status_code == 404:
            return info  # no release yet
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.debug(f"Vérification de mise à jour impossible : {e}")
        info.error = "vérification impossible (hors ligne ?)"
        return info
    tag = str(data.get("tag_name") or "")
    info.latest = tag.lstrip("v") or None
    info.url = data.get("html_url")
    info.available = bool(tag) and newer(tag, current)
    return info
