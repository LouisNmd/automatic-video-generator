"""Search and fetch pictures on Wikimedia Commons (MediaWiki API, free, no key).

Rules followed, read in Wikimedia's documentation in December 2026:

- a ``User-Agent`` that names the program and gives a way to reach its author (without one, the per-minute
  limit is 20 times lower, and a library's default agent is refused);
- requests made one after the other, never in parallel;
- thumbnails only in the standard widths (``THUMBNAIL_WIDTH`` is one of them).

Every picture is refused unless its licence is recognised: an unknown wording is a refusal, not a guess.
"""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlparse

import requests
from pydantic import BaseModel
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "automatic-video-generator/1.0 (https://github.com/LouisNmd/automatic-video-generator)"
TIMEOUT = 15
THUMBNAIL_WIDTH = 500
MIN_WIDTH = 1080
MAX_BYTES = 25 * 1024 * 1024
RESULTS = 8
MIMES = ("image/jpeg", "image/png", "image/webp")
#: Licence families a setting may accept.
FAMILIES = ("pd", "cc0", "cc-by", "cc-by-sa")
UNKNOWN_AUTHOR = "auteur inconnu"
MAX_NAME = 80

_LICENCE_PATTERNS = (
    ("pd", r"public domain|pd|pd-[a-z0-9-]+"),
    ("cc0", r"cc0(?: 1\.0)?"),
    ("cc-by-sa", r"cc by-sa \d\.\d(?: [a-z-]{2,8})?"),
    ("cc-by", r"cc by \d\.\d(?: [a-z-]{2,8})?"),
)
#: Words of the categories or restrictions that mean an identifiable living person or a child. A weak filter:
#: the screen says that the person choosing has the last word.
_PEOPLE = re.compile(r"living people|personality|\bchildren\b|\bchild\b|\bminors\b", re.IGNORECASE)


class ArchiveError(RuntimeError):
    """A French message for the screen."""


class ArchivePicture(BaseModel):
    title: str
    #: The exact name of the file on Commons: what is asked again to use it.
    title_key: str
    author: str
    license: str
    family: str
    license_url: str = ""
    page_url: str
    url: str
    thumbnail: str
    width: int
    height: int
    size: int
    mime: str


def licence_family(name: str) -> str | None:
    wording = " ".join(name.lower().split())
    for family, pattern in _LICENCE_PATTERNS:
        if re.fullmatch(pattern, wording):
            return family
    return None


def _plain(value: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", value))
    text = " ".join(text.split())
    return text if len(text) <= MAX_NAME else text[: MAX_NAME - 1].rstrip() + "…"


def _wikimedia_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    return url if parsed.scheme == "https" and host.endswith((".wikimedia.org", ".wikipedia.org")) else ""


def read_page(page: dict[str, Any], licences: list[str]) -> tuple[ArchivePicture | None, str]:
    """One page of an API answer → the picture, or None and why it is refused (French)."""
    info = (page.get("imageinfo") or [{}])[0]
    meta = info.get("extmetadata") or {}

    def value(key: str) -> str:
        return str((meta.get(key) or {}).get("value") or "")

    title = _plain(str(page.get("title", "")).removeprefix("File:").rsplit(".", 1)[0].replace("_", " "))
    licence = _plain(value("LicenseShortName"))
    family = licence_family(licence)
    if family is None or family not in licences or value("NonFree").lower() in ("true", "1"):
        return None, f"Licence non acceptée : {licence or 'absente'}."
    if info.get("mime") not in MIMES:
        return None, "Ce n'est pas une image JPEG, PNG ou WebP."
    if int(info.get("width") or 0) < MIN_WIDTH:
        return None, f"Image trop petite ({info.get('width')} px de large, {MIN_WIDTH} au moins)."
    if not 0 < int(info.get("size") or 0) <= MAX_BYTES:
        return None, "Fichier trop lourd (25 Mo au plus)."
    if _PEOPLE.search(value("Categories")) or _PEOPLE.search(value("Restrictions")):
        return None, "Image d'une personne identifiable vivante ou d'un enfant : refusée."
    author = _plain(value("Artist"))
    if not author:
        if family not in ("pd", "cc0"):
            return None, "Auteur inconnu : le crédit obligatoire est impossible."
        author = UNKNOWN_AUTHOR
    url, page_url = _wikimedia_url(str(info.get("url", ""))), _wikimedia_url(str(info.get("descriptionurl", "")))
    if not url or not page_url:
        return None, "Adresse de l'image absente."
    picture = ArchivePicture(
        title=title,
        title_key=str(page.get("title", "")),
        author=author,
        license=licence,
        family=family,
        license_url=value("LicenseUrl") if value("LicenseUrl").startswith("http") else "",
        page_url=page_url,
        url=url,
        thumbnail=_wikimedia_url(str(info.get("thumburl", ""))) or url,
        width=int(info["width"]),
        height=int(info.get("height") or 0),
        size=int(info["size"]),
        mime=str(info["mime"]),
    )
    return picture, ""


@retry(
    stop=stop_after_attempt(2),
    wait=wait_fixed(2),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    reraise=True,
)
def _get(url: str, **kwargs: Any) -> requests.Response:
    return requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, **kwargs)


def _query(params: dict[str, Any]) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": THUMBNAIL_WIDTH,
        **params,
    }
    try:
        response = _get(API, params=params)
        if response.status_code == 429:
            raise ArchiveError("Wikimedia Commons reçoit trop de demandes : réessayez dans une minute.")
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        raise ArchiveError(f"Wikimedia Commons est injoignable ({type(e).__name__}). Réessayez plus tard.") from e
    if "error" in data:
        raise ArchiveError(f"Wikimedia Commons a refusé la recherche ({data['error'].get('code', '?')}).")
    pages = (data.get("query") or {}).get("pages") or []
    return sorted(pages, key=lambda page: page.get("index", 0))


def search(text: str, licences: list[str]) -> list[ArchivePicture]:
    """The first usable pictures for ``text``."""
    pages = _query({"generator": "search", "gsrsearch": f"filetype:bitmap {text}", "gsrnamespace": 6, "gsrlimit": 30})
    found = (read_page(page, licences)[0] for page in pages)
    return [picture for picture in found if picture is not None][:RESULTS]


def picture(title: str, licences: list[str]) -> ArchivePicture:
    """The picture named ``title``, read again from Commons: what a client sends is never trusted."""
    pages = _query({"titles": f"File:{title.removeprefix('File:')}"})
    if not pages or pages[0].get("missing"):
        raise ArchiveError("Image introuvable sur Wikimedia Commons.")
    found, refusal = read_page(pages[0], licences)
    if found is None:
        raise ArchiveError(refusal)
    return found


def fetch_image(found: ArchivePicture) -> bytes:
    """The original file, never more than ``MAX_BYTES``."""
    try:
        with _get(found.url, stream=True) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_content(1 << 16):
                data += block
                if len(data) > MAX_BYTES:
                    raise ArchiveError("Fichier trop lourd (25 Mo au plus).")
    except requests.RequestException as e:
        raise ArchiveError(f"Téléchargement impossible ({type(e).__name__}). Réessayez plus tard.") from e
    return bytes(data)
