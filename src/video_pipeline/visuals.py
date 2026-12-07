"""Visuals: archive images (Wikimedia Commons) and stock photos (Pixabay).

For each scene the fetcher tries, in order:

1. Wikimedia Commons with ``archive_query`` (real people, places, documents
   of the period) when the script gives one;
2. Pixabay with ``visual_query`` (illustrative stock photos);
3. Pixabay with a shorter version of ``visual_query``;
4. Wikimedia Commons with ``visual_query``.

``visuals/index.json`` remembers, for each scene, the queries used and the
chosen image (source, author, licence). A scene is fetched again only when
its queries change or when a regeneration is forced. An image replaced by
hand (``visuals/scene_03.jpg`` or ``.png``…) is always kept. The same image
is never used for two scenes.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from pathlib import Path
from typing import Any, ClassVar

import requests
from loguru import logger
from pydantic import BaseModel, Field
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings

INDEX = "index.json"
CREDITS = "credits.txt"
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
USER_AGENT = "automatic-video-generator/0.3 (https://github.com/LouisNmd/automatic-video-generator)"


class Candidate(BaseModel):
    """An image found by a provider, not downloaded yet."""

    source: str
    source_id: str
    download_url: str
    page_url: str
    width: int
    height: int
    author: str = ""
    license: str = ""
    #: True when the licence requires crediting the author (CC BY, CC BY-SA…).
    attribution_required: bool = False


class VisualEntry(BaseModel):
    query: str
    file: str
    source: str = "pixabay"
    source_id: str | None = None
    source_url: str | None = None
    author: str = ""
    license: str = ""
    attribution_required: bool = False
    sha256: str | None = None
    #: Images already shown for this scene and rejected with ``regenerate``.
    rejected: list[str] = Field(default_factory=list)

    @property
    def key(self) -> str | None:
        return f"{self.source}:{self.source_id}" if self.source_id else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def _meta_field(meta: dict[str, Any], name: str) -> str:
    """Plain-text value of a Commons ``extmetadata`` field (values are HTML)."""
    return _strip_html(str(meta.get(name, {}).get("value", "")))


def scene_image(output_dir: Path, index: int) -> Path | None:
    """Return the image file of scene ``index`` whatever its extension."""
    for suffix in _IMAGE_SUFFIXES:
        candidate = output_dir / f"scene_{index:02d}{suffix}"
        if candidate.exists():
            return candidate
    return None


def scene_queries(scene: dict[str, Any]) -> str:
    """Everything that decides which image a scene gets (cache key)."""
    return f"{scene.get('archive_query') or ''}|{scene.get('visual_query') or ''}"


def shorten_query(query: str) -> str | None:
    """Drop the last word(s) of a query to broaden it ("old royal crown velvet" → "old royal crown")."""
    words = query.split()
    return " ".join(words[: max(1, len(words) // 2 + 1)]) if len(words) > 2 else None


class PixabayProvider:
    """Pixabay: free stock photos (Pixabay licence, no attribution required).

    Pixabay asks that API answers be cached for 24 hours and that images be
    downloaded rather than hotlinked; both are done here.
    """

    name = "pixabay"
    API_URL = "https://pixabay.com/api/"
    CACHE_TTL = 24 * 3600
    _ORIENTATIONS: ClassVar[dict[str, str]] = {"portrait": "vertical", "landscape": "horizontal"}

    def __init__(self, settings: Settings, cache_path: Path | None = None) -> None:
        self.settings = settings
        self.cache_path = cache_path if cache_path is not None else settings.temp_dir / "pixabay_cache.json"

    @property
    def orientation(self) -> str:
        return self._ORIENTATIONS.get(self.settings.visuals.preferred_orientation, "all")

    def search(self, query: str) -> list[Candidate]:
        if not self.settings.pixabay_api_key:
            logger.warning("PIXABAY_API_KEY vide : Pixabay ignoré")
            return []
        cache_key = f"{self.orientation}|{query.lower()}"
        cache = self._load_cache()
        cached = cache.get(cache_key)
        if cached and time.time() - cached["at"] < self.CACHE_TTL:
            return self.parse(cached["data"])
        data = self._request(query)
        cache[cache_key] = {"at": time.time(), "data": data}
        self._save_cache(cache)
        return self.parse(data)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)
    def _request(self, query: str) -> dict[str, Any]:
        resp = requests.get(
            self.API_URL,
            params={
                "key": self.settings.pixabay_api_key,
                "q": query[:100],
                "image_type": "photo",
                "orientation": self.orientation,
                "safesearch": "true",
                "order": "popular",
                "per_page": "20",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    @classmethod
    def parse(cls, data: dict[str, Any]) -> list[Candidate]:
        """Turn an API answer into candidates (``largeImageURL`` is at most 1280 px)."""
        candidates = []
        for hit in data.get("hits", []):
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if not url:
                continue
            # The returned size is the original's; the downloaded file is capped at 1280 px.
            scale = min(1.0, 1280 / max(hit.get("imageWidth", 1280), hit.get("imageHeight", 1280), 1))
            candidates.append(
                Candidate(
                    source=cls.name,
                    source_id=str(hit["id"]),
                    download_url=url,
                    page_url=hit.get("pageURL", ""),
                    width=int(hit.get("imageWidth", 0) * scale),
                    height=int(hit.get("imageHeight", 0) * scale),
                    author=hit.get("user", ""),
                    license="Pixabay Content License",
                )
            )
        return candidates

    def _load_cache(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        now = time.time()
        return {k: v for k, v in raw.items() if now - v.get("at", 0) < self.CACHE_TTL} if isinstance(raw, dict) else {}

    def _save_cache(self, cache: dict[str, Any]) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            logger.warning(f"Cache Pixabay non écrit : {e}")


class CommonsProvider:
    """Wikimedia Commons: free archive images (public domain, CC0, CC BY, CC BY-SA)."""

    name = "commons"
    _ACCEPTED_LICENSES = ("public domain", "pd", "cc0", "cc by")

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)
    def search(self, query: str) -> list[Candidate]:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            headers={"User-Agent": USER_AGENT},
            params={
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": "6",
                "gsrlimit": "15",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": "1600",
                "iiextmetadatafilter": "LicenseShortName|Artist|AttributionRequired|NonFree",
            },
            timeout=15,
        )
        resp.raise_for_status()
        return self.parse(resp.json())

    @classmethod
    def parse(cls, data: dict[str, Any]) -> list[Candidate]:
        """Turn an API answer into candidates, keeping only free licences."""
        pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0))
        candidates = []
        for page in pages:
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            license_name = _meta_field(meta, "LicenseShortName")
            if _meta_field(meta, "NonFree").lower() == "true" or not license_name.lower().startswith(
                cls._ACCEPTED_LICENSES
            ):
                continue
            if info.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
                continue
            candidates.append(
                Candidate(
                    source=cls.name,
                    source_id=str(page.get("pageid")),
                    download_url=info.get("thumburl") or info["url"],
                    page_url=info.get("descriptionurl", ""),
                    width=info.get("thumbwidth") or info.get("width", 0),
                    height=info.get("thumbheight") or info.get("height", 0),
                    author=_meta_field(meta, "Artist"),
                    license=license_name,
                    attribution_required=_meta_field(meta, "AttributionRequired").lower() == "true",
                )
            )
        return candidates


class VisualsFetcher:
    """Find and download one image per scene."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers: dict[str, Any] = {"pixabay": PixabayProvider(settings), "commons": CommonsProvider(settings)}

    def fetch_for_scenes(
        self, scenes: list[dict[str, Any]], output_dir: Path, force: set[int] | None = None
    ) -> list[Path]:
        """Make sure every scene has an image and return them in order.

        Args:
            scenes: scenes of ``script.json``.
            output_dir: the run's ``visuals`` folder.
            force: scene indexes to fetch again with a different image.

        Raises:
            RuntimeError: if some scenes have no image; the others are kept.
        """
        force = force or set()
        output_dir.mkdir(parents=True, exist_ok=True)
        index = self._load_index(output_dir)
        paths: list[Path] = []
        failures: list[str] = []
        reused = 0

        for i, scene in enumerate(scenes):
            queries = scene_queries(scene)
            entry = index.get(str(i))
            existing = scene_image(output_dir, i)
            replaced_by_hand = existing is not None and (entry is None or entry.sha256 != _sha256(existing))

            if existing and i not in force and (replaced_by_hand or (entry and entry.query == queries)):
                if replaced_by_hand and entry and entry.query != queries:
                    logger.warning(f"Scène {i} : image remplacée à la main conservée malgré la nouvelle requête")
                if replaced_by_hand:
                    index[str(i)] = VisualEntry(
                        query=queries,
                        file=existing.name,
                        source="manuel",
                        sha256=_sha256(existing),
                        rejected=entry.rejected if entry else [],
                    )
                paths.append(existing)
                reused += 1
                continue

            rejected = list(entry.rejected) if entry else []
            if entry and i in force and entry.key:
                rejected.append(entry.key)
            used_elsewhere = {e.key for k, e in index.items() if k != str(i) and e.key and int(k) < len(scenes)}
            try:
                new_entry = self._fetch_scene(scene, output_dir, i, set(rejected) | used_elsewhere)
            except Exception as e:
                logger.error(f"Scène {i} : aucun visuel ({e})")
                failures.append(f"scène {i} ({scene.get('visual_query')})")
                continue
            if existing and existing.name != new_entry.file:
                existing.unlink()
            new_entry.query = queries
            new_entry.rejected = rejected
            index[str(i)] = new_entry
            paths.append(output_dir / new_entry.file)

        self._save_index(output_dir, index)
        self._write_credits(output_dir, index, len(scenes))
        logger.info(f"Visuals: {len(scenes) - reused - len(failures)} téléchargés, {reused} réutilisés")
        if failures:
            raise RuntimeError(
                "Visuels manquants : "
                + ", ".join(failures)
                + ". Modifiez visual_query/archive_query dans script.json ou déposez une image dans visuals/, "
                "puis relancez resume."
            )
        return paths

    def attempts(self, scene: dict[str, Any]) -> list[tuple[str, str]]:
        """(provider, query) pairs tried in order for a scene."""
        visual = (scene.get("visual_query") or "").strip() or "historical scene"
        archive = (scene.get("archive_query") or "").strip()
        plan: list[tuple[str, str]] = []
        if archive:
            plan.append(("commons", archive))
        plan.append(("pixabay", visual))
        shorter = shorten_query(visual)
        if shorter:
            plan.append(("pixabay", shorter))
        plan.append(("commons", visual))
        return plan

    def _fetch_scene(self, scene: dict[str, Any], output_dir: Path, index: int, exclude: set[str]) -> VisualEntry:
        errors = []
        for provider_name, query in self.attempts(scene):
            try:
                candidates = self.providers[provider_name].search(query)
            except Exception as e:
                errors.append(f"{provider_name} « {query} » : {e}")
                continue
            chosen = self._choose(candidates, exclude)
            if chosen is None:
                errors.append(f"{provider_name} « {query} » : aucun résultat utilisable")
                continue
            return self._download(chosen, output_dir, index)
        raise LookupError(" ; ".join(errors))

    def _choose(self, candidates: list[Candidate], exclude: set[str]) -> Candidate | None:
        fresh = [c for c in candidates if f"{c.source}:{c.source_id}" not in exclude]
        min_width = self.settings.visuals.min_width
        large = [c for c in fresh if max(c.width, c.height) >= min_width]
        pool = large or fresh
        return pool[0] if pool else None

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)
    def _download(self, candidate: Candidate, output_dir: Path, index: int) -> VisualEntry:
        resp = requests.get(candidate.download_url, headers={"User-Agent": USER_AGENT}, timeout=30)
        resp.raise_for_status()
        suffix = ".png" if resp.headers.get("content-type", "").startswith("image/png") else ".jpg"
        output_path = output_dir / f"scene_{index:02d}{suffix}"
        output_path.write_bytes(resp.content)
        logger.info(f"Scène {index} : image {candidate.source} ({candidate.license}) → {output_path.name}")
        return VisualEntry(
            query="",
            file=output_path.name,
            source=candidate.source,
            source_id=candidate.source_id,
            source_url=candidate.page_url,
            author=candidate.author,
            license=candidate.license,
            attribution_required=candidate.attribution_required,
            sha256=_sha256(output_path),
        )

    @staticmethod
    def _write_credits(output_dir: Path, index: dict[str, VisualEntry], count: int) -> None:
        """Write the image credits (needed in the post description for CC BY / CC BY-SA images)."""
        lines = []
        for key in sorted(index, key=int):
            entry = index[key]
            if int(key) >= count or entry.source == "manuel":
                continue
            author = f"{entry.author}, " if entry.author else ""
            lines.append(f"Scène {key} : {author}{entry.license} — {entry.source_url}")
        (output_dir.parent / CREDITS).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    @staticmethod
    def _load_index(output_dir: Path) -> dict[str, VisualEntry]:
        path = output_dir / INDEX
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {key: VisualEntry.model_validate(value) for key, value in raw.items()}

    @staticmethod
    def _save_index(output_dir: Path, index: dict[str, VisualEntry]) -> None:
        data = {key: entry.model_dump() for key, entry in sorted(index.items(), key=lambda kv: int(kv[0]))}
        (output_dir / INDEX).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
