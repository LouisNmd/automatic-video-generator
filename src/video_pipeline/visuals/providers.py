"""Free archive sources.

Each source turns a query into :class:`Candidate` images and keeps only
images that may be reused in a monetised video: public domain, CC0, CC BY
and CC BY-SA, or "no known restrictions on publication" (Library of
Congress).

- ``wikipedia``: images of the Wikipedia article about a person, place or
  event (``visual.entities``), the most reliable match. The files live on
  Wikimedia Commons; fair-use files hosted by Wikipedia itself are left out.
- ``commons``: Wikimedia Commons search.
- ``loc``: Library of Congress photos (press photos, prints, posters).
- ``europeana``: European libraries, archives and museums (free key).
- ``met``: The Metropolitan Museum of Art, public-domain works.
- ``smithsonian``: Smithsonian Open Access, CC0 (free api.data.gov key).
"""

from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import requests
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config import Settings
from .models import Candidate

USER_AGENT = "automatic-video-generator/0.4 (https://github.com/LouisNmd/automatic-video-generator)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

_retry = retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)


class Provider(Protocol):
    name: str

    def search(self, query: str) -> list[Candidate]: ...


@_retry
def get_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT, **(headers or {})}, timeout=20)
    resp.raise_for_status()
    return resp.json()


def _first(value: Any) -> str:
    """First item of a list, or the value itself, as text."""
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").strip()


def _strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


# ------------------------------------------------------------------ Commons


def _meta_field(meta: dict[str, Any], name: str) -> str:
    """Plain-text value of a Commons ``extmetadata`` field (values are HTML)."""
    return _strip_html(str(meta.get(name, {}).get("value", "")))


_ACCEPTED_COMMONS_LICENSES = ("public domain", "pd", "cc0", "cc by")
_SKIPPED_FILES = re.compile(
    r"(?i)(\.(svg|gif|tiff?|pdf|djvu|og[gv]|webm|mp3)$|signature|coat[_ ]of[_ ]arms|flag[_ ]of|logo|icon)"
)


def commons_candidates(pages: list[dict[str, Any]], source: str = "commons") -> list[Candidate]:
    """Turn Commons ``imageinfo`` pages into candidates, keeping only free licences."""
    candidates = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        license_name = _meta_field(meta, "LicenseShortName")
        if _meta_field(meta, "NonFree").lower() == "true" or not license_name.lower().startswith(
            _ACCEPTED_COMMONS_LICENSES
        ):
            continue
        if info.get("mime") not in ("image/jpeg", "image/png", "image/webp", "image/tiff"):
            continue
        thumb = info.get("thumburl") or info.get("url", "")
        title = _meta_field(meta, "ObjectName") or str(page.get("title", "")).split(":", 1)[-1].rsplit(".", 1)[0]
        candidates.append(
            Candidate(
                source=source,
                source_id=str(page.get("pageid") or page.get("title")),
                download_url=thumb or info["url"],
                thumb_url=re.sub(r"/\d+px-", "/480px-", thumb) if "px-" in thumb else thumb,
                page_url=info.get("descriptionurl", ""),
                width=info.get("thumbwidth") or info.get("width", 0),
                height=info.get("thumbheight") or info.get("height", 0),
                title=title.replace("_", " "),
                date=_meta_field(meta, "DateTimeOriginal")[:40],
                author=_meta_field(meta, "Artist")[:120],
                license=license_name,
                attribution_required=_meta_field(meta, "AttributionRequired").lower() == "true",
            )
        )
    return candidates


_IMAGEINFO = {
    "prop": "imageinfo",
    "iiprop": "url|size|mime|extmetadata",
    "iiurlwidth": "1600",
    "iiextmetadatafilter": "LicenseShortName|Artist|AttributionRequired|NonFree|ObjectName|DateTimeOriginal",
}


class CommonsProvider:
    name = "commons"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, query: str) -> list[Candidate]:
        data = get_json(
            COMMONS_API,
            {
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": "6",
                "gsrlimit": "15",
                **_IMAGEINFO,
            },
        )
        return self.parse(data)

    @staticmethod
    def parse(data: dict[str, Any]) -> list[Candidate]:
        pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0))
        return commons_candidates(pages)


# ---------------------------------------------------------------- Wikipedia


class WikipediaProvider:
    """Images shown in the Wikipedia article about an entity, main image first."""

    name = "wikipedia"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, query: str) -> list[Candidate]:
        for lang in self.settings.visuals.wikipedia_languages:
            files = self.article_files(lang, query)
            if files:
                return self.files_info(files)
        return []

    def article_files(self, lang: str, title: str) -> list[str]:
        """File names used in the article ``title`` (found by search if the title is not exact)."""
        api = f"https://{lang}.wikipedia.org/w/api.php"
        page = self._page(api, title)
        if page is None:
            found = get_json(
                api,
                {
                    "action": "query",
                    "format": "json",
                    "formatversion": "2",
                    "list": "search",
                    "srsearch": title,
                    "srlimit": "1",
                    "srnamespace": "0",
                },
            )
            hits = found.get("query", {}).get("search", [])
            if not hits:
                return []
            page = self._page(api, hits[0]["title"])
            if page is None:
                return []
        names = []
        if page.get("pageimage"):
            names.append(str(page["pageimage"]))
        # Localised namespaces ("Fichier:", "Datei:"…) are dropped: Commons wants "File:".
        names += [str(image["title"]).split(":", 1)[-1] for image in page.get("images", [])]
        unique = list(dict.fromkeys(name.replace(" ", "_") for name in names))
        return [name for name in unique if not _SKIPPED_FILES.search(name)][:25]

    @staticmethod
    def _page(api: str, title: str) -> dict[str, Any] | None:
        data = get_json(
            api,
            {
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "redirects": "1",
                "titles": title,
                "prop": "pageimages|images",
                "piprop": "name",
                "imlimit": "50",
            },
        )
        pages = data.get("query", {}).get("pages", [])
        if not pages or pages[0].get("missing"):
            return None
        page: dict[str, Any] = pages[0]
        return page

    @staticmethod
    def files_info(names: list[str]) -> list[Candidate]:
        data = get_json(
            COMMONS_API,
            {
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "titles": "|".join(f"File:{name}" for name in names),
                **_IMAGEINFO,
            },
        )
        # Keep the article's order (main image first). Files missing from Commons are
        # local fair-use files: they have no imageinfo and are dropped.
        order = {f"File:{name}".replace("_", " "): i for i, name in enumerate(names)}
        pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: order.get(p.get("title", ""), 999))
        return commons_candidates(pages, source="wikipedia")


# --------------------------------------------------------- Library of Congress


def _loc_images(urls: list[str]) -> list[tuple[int, int, str]]:
    """(width, height, url) of the JPEG versions listed in ``image_url`` ("...jpg#h=467&w=640")."""
    sizes = []
    for url in urls:
        base, _, fragment = url.partition("#")
        if not base.lower().endswith((".jpg", ".jpeg")):
            continue
        params = dict(part.split("=", 1) for part in fragment.split("&") if "=" in part)
        try:
            sizes.append((int(params.get("w", 0)), int(params.get("h", 0)), base))
        except ValueError:
            continue
    return sorted(sizes)


class LocProvider:
    name = "loc"
    API_URL = "https://www.loc.gov/photos/"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, query: str) -> list[Candidate]:
        return self.parse(get_json(self.API_URL, {"q": query, "fo": "json", "c": "25", "at": "results"}))

    @staticmethod
    def parse(data: dict[str, Any]) -> list[Candidate]:
        candidates = []
        for result in data.get("results", []):
            item = result.get("item") or {}
            rights = " ".join(str(v) for v in (item.get("rights_advisory"), item.get("rights_information")) if v)
            # Only items the Library says may be published freely.
            if result.get("access_restricted") or "no known restrictions" not in rights.lower():
                continue
            images = _loc_images(result.get("image_url") or [])
            if not images:
                continue
            width, height, full = images[-1]
            thumb = next((url for w, _, url in images if w >= 300), full)
            candidates.append(
                Candidate(
                    source="loc",
                    source_id=str(result.get("id", full)).rstrip("/").rsplit("/", 1)[-1],
                    download_url=full,
                    thumb_url=thumb,
                    page_url=str(result.get("url", "")),
                    width=width,
                    height=height,
                    title=str(result.get("title", "")),
                    date=str(result.get("date", ""))[:4],
                    author=", ".join(str(c) for c in result.get("contributor", []))[:120],
                    license="No known restrictions on publication (Library of Congress)",
                )
            )
        return candidates


# ------------------------------------------------------------------ Europeana


def europeana_license(rights_url: str) -> tuple[str, bool] | None:
    """Licence name and whether attribution is required; None when the rights are not open."""
    url = rights_url.lower()
    version = re.search(r"/(\d\.\d)/", url)
    suffix = f" {version.group(1)}" if version else ""
    if "publicdomain/mark" in url:
        return "Public domain", False
    if "publicdomain/zero" in url:
        return "CC0", False
    if "/licenses/by-sa/" in url:
        return f"CC BY-SA{suffix}", True
    if "/licenses/by/" in url:
        return f"CC BY{suffix}", True
    return None


class EuropeanaProvider:
    name = "europeana"
    API_URL = "https://api.europeana.eu/record/v2/search.json"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._warned = False

    def search(self, query: str) -> list[Candidate]:
        if not self.settings.europeana_api_key:
            if not self._warned:
                logger.warning("EUROPEANA_API_KEY vide : Europeana ignoré")
                self._warned = True
            return []
        data = get_json(
            self.API_URL,
            {
                "wskey": self.settings.europeana_api_key,
                "query": query,
                "reusability": "open",
                "media": "true",
                "thumbnail": "true",
                "qf": "TYPE:IMAGE",
                "rows": "20",
                "profile": "standard",
            },
        )
        return self.parse(data, self.settings.visuals.europeana_excluded_providers)

    @staticmethod
    def parse(data: dict[str, Any], excluded_providers: list[str]) -> list[Candidate]:
        candidates = []
        for item in data.get("items", []):
            provider = _first(item.get("dataProvider"))
            if any(name.lower() in provider.lower() for name in excluded_providers):
                continue
            licence = europeana_license(_first(item.get("rights")))
            full = _first(item.get("edmIsShownBy"))
            if licence is None or not full:
                continue
            candidates.append(
                Candidate(
                    source="europeana",
                    source_id=str(item.get("id", full)),
                    download_url=full,
                    thumb_url=_first(item.get("edmPreview")) or full,
                    page_url=str(item.get("guid", "")),
                    title=_first(item.get("title")),
                    date=_first(item.get("year")),
                    author=(_first(item.get("dcCreator")) or provider)[:120],
                    license=licence[0],
                    attribution_required=licence[1],
                )
            )
        return candidates


# ------------------------------------------------------------------------ Met


class MetProvider:
    name = "met"
    SEARCH_URL = "https://collectionapi.metmuseum.org/public/collection/v1.1/search"
    OBJECT_URL = "https://collectionapi.metmuseum.org/public/collection/v1/objects/{}"
    MAX_OBJECTS = 8

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, query: str) -> list[Candidate]:
        data = get_json(self.SEARCH_URL, {"q": query, "hasImages": "true", "limit": "20"})
        ids = self.object_ids(data)[: self.MAX_OBJECTS]
        with ThreadPoolExecutor(max_workers=4) as pool:
            objects = list(pool.map(self._object, ids))
        return [c for c in (self.parse_object(o) for o in objects if o) if c]

    @staticmethod
    def object_ids(data: dict[str, Any]) -> list[int]:
        ids = data.get("objectIDs")
        if ids is None:  # paginated answer: a list of objects
            ids = [o.get("objectID") for o in data.get("objects") or data.get("data") or [] if isinstance(o, dict)]
        return [int(i) for i in ids or [] if i]

    def _object(self, object_id: int) -> dict[str, Any] | None:
        try:
            data: dict[str, Any] = get_json(self.OBJECT_URL.format(object_id))
            return data
        except Exception as e:
            logger.debug(f"Met {object_id} : {e}")
            return None

    @staticmethod
    def parse_object(obj: dict[str, Any]) -> Candidate | None:
        if not obj.get("isPublicDomain") or not obj.get("primaryImage"):
            return None
        return Candidate(
            source="met",
            source_id=str(obj.get("objectID")),
            download_url=str(obj["primaryImage"]),
            thumb_url=str(obj.get("primaryImageSmall") or obj["primaryImage"]),
            page_url=str(obj.get("objectURL", "")),
            title=str(obj.get("title", "")),
            date=str(obj.get("objectDate", "")),
            author=str(obj.get("artistDisplayName", ""))[:120],
            license="CC0 (The Met Open Access)",
        )


# ---------------------------------------------------------------- Smithsonian


class SmithsonianProvider:
    name = "smithsonian"
    API_URL = "https://api.si.edu/openaccess/api/v1.0/search"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._warned = False

    def search(self, query: str) -> list[Candidate]:
        if not self.settings.smithsonian_api_key:
            if not self._warned:
                logger.warning("SMITHSONIAN_API_KEY vide : Smithsonian ignoré")
                self._warned = True
            return []
        data = get_json(
            self.API_URL,
            {
                "q": f'{query} AND online_media_type:"Images"',
                "rows": "20",
                "api_key": self.settings.smithsonian_api_key,
            },
        )
        return self.parse(data)

    @staticmethod
    def parse(data: dict[str, Any]) -> list[Candidate]:
        candidates = []
        for row in data.get("response", {}).get("rows", []):
            content = row.get("content") or {}
            desc = content.get("descriptiveNonRepeating") or {}
            media = [
                m
                for m in (desc.get("online_media") or {}).get("media", [])
                if m.get("type") == "Images" and (m.get("usage") or {}).get("access") == "CC0" and m.get("content")
            ]
            if not media:
                continue
            full = str(media[0]["content"])
            if "deliveryService" in full and "max=" not in full:
                full += "&max=1600"
            title = desc.get("title")
            dates = (content.get("indexedStructured") or {}).get("date") or [""]
            candidates.append(
                Candidate(
                    source="smithsonian",
                    source_id=str(row.get("id", full)),
                    download_url=full,
                    thumb_url=str(media[0].get("thumbnail") or full),
                    page_url=str(desc.get("record_link") or desc.get("guid") or ""),
                    title=str(title.get("content", "") if isinstance(title, dict) else title or ""),
                    date=str(dates[0]),
                    author=str(desc.get("data_source", ""))[:120],
                    license="CC0 (Smithsonian Open Access)",
                )
            )
        return candidates


PROVIDERS: dict[str, type[Any]] = {
    "wikipedia": WikipediaProvider,
    "commons": CommonsProvider,
    "loc": LocProvider,
    "europeana": EuropeanaProvider,
    "met": MetProvider,
    "smithsonian": SmithsonianProvider,
}


def build_providers(settings: Settings) -> dict[str, Provider]:
    unknown = set(settings.visuals.sources) - set(PROVIDERS)
    if unknown:
        raise ValueError(f"visuals.sources : source inconnue {sorted(unknown)} (connues : {sorted(PROVIDERS)})")
    return {name: PROVIDERS[name](settings) for name in settings.visuals.sources}
