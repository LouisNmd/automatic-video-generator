"""Download of a large file: once, resumable, checked before being kept.

HTTPS only, redirects only to GitHub. A file is written under a ``.part`` name and renamed once its hash is right;
a cancel or a cut keeps the ``.part`` and the next call goes on from there.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from ..core.hashing import sha256_stream

#: What a cut or an unreachable server raises.
NetworkError = requests.RequestException

#: Free space kept beyond what is left to download.
MARGIN = 200_000_000


class DownloadError(Exception):
    """A French message."""


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


def _open(url: str, start: int) -> Any:
    """The answer for ``url`` from byte ``start``, following redirects one by one."""
    headers = {"Range": f"bytes={start}-"} if start else {}
    for _ in range(6):
        if not _allowed(url):
            raise DownloadError("Adresse de téléchargement refusée (HTTPS et GitHub uniquement).")
        response = requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=False)
        if response.status_code not in (301, 302, 303, 307, 308):
            response.raise_for_status()
            return response
        url = urljoin(url, response.headers.get("location", ""))
        response.close()
    raise DownloadError("Trop de redirections.")


def fetch(
    url: str,
    size: int,
    sha256: str,
    target: Path,
    on_bytes: Callable[[int], None],
    cancelled: Callable[[], bool],
) -> bool:
    """Download ``url`` into ``target``, checked against ``size`` and ``sha256``. False when cancelled (partial kept).

    Raises:
        DownloadError: (French) not enough room, a cut, or a file that is not the expected one.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    have = partial.stat().st_size if partial.is_file() else 0
    if have > size:
        partial.unlink()
        have = 0
    left = size - have
    if shutil.disk_usage(target.parent).free < left + MARGIN:
        raise DownloadError(f"Pas assez d'espace disque : il faut environ {(left + MARGIN) // 1_000_000} Mo libres.")
    if left:
        with _open(url, have) as response:
            if have and response.status_code != 206:
                have = 0  # the server sends the whole file again
            on_bytes(have)
            with partial.open("ab" if have else "wb") as handle:
                for block in response.iter_content(1 << 20):
                    if cancelled():
                        return False
                    handle.write(block)
                    have += len(block)
                    on_bytes(have)
                    if have > size:
                        break
    if have < size:
        raise DownloadError("Téléchargement interrompu : relancez-le, il reprendra où il en était.")
    if have != size or sha256_stream(partial) != sha256:
        partial.unlink()
        raise DownloadError("Le fichier reçu n'est pas celui attendu : il a été effacé, rien n'est utilisé.")
    partial.replace(target)
    return True
