"""Visuals fetcher using the Pexels API, with a per-scene cache.

``visuals/index.json`` remembers, for each scene, the query used and the
downloaded photo. A scene is fetched again only when its ``visual_query``
changes or when a regeneration is forced. An image replaced by hand
(``visuals/scene_03.jpg`` or ``.png``…) is always kept.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import requests
from loguru import logger
from pydantic import BaseModel, Field
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings

INDEX = "index.json"
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


class VisualEntry(BaseModel):
    query: str
    file: str
    source: str = "pexels"
    source_id: str | None = None
    source_url: str | None = None
    sha256: str | None = None
    #: Photos already shown for this scene and rejected with ``regenerate``.
    rejected: list[str] = Field(default_factory=list)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scene_image(output_dir: Path, index: int) -> Path | None:
    """Return the image file of scene ``index`` whatever its extension."""
    for suffix in _IMAGE_SUFFIXES:
        candidate = output_dir / f"scene_{index:02d}{suffix}"
        if candidate.exists():
            return candidate
    return None


class VisualsFetcher:
    """Fetch and download stock visuals from Pexels."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = "https://api.pexels.com/v1"
        self.headers = {"Authorization": settings.pexels_api_key}

    def fetch_for_scenes(
        self, scenes: list[dict[str, Any]], output_dir: Path, force: set[int] | None = None
    ) -> list[Path]:
        """Make sure every scene has an image and return them in order.

        Args:
            scenes: scenes of ``script.json``.
            output_dir: the run's ``visuals`` folder.
            force: scene indexes to fetch again with a different photo.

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
            query = scene.get("visual_query") or "historical scene"
            entry = index.get(str(i))
            existing = scene_image(output_dir, i)
            replaced_by_hand = existing is not None and (entry is None or entry.sha256 != _sha256(existing))

            if existing and i not in force and (replaced_by_hand or (entry and entry.query == query)):
                if replaced_by_hand and entry and entry.query != query:
                    logger.warning(f"Scène {i} : image remplacée à la main conservée malgré la nouvelle requête")
                paths.append(existing)
                reused += 1
                continue

            rejected = list(entry.rejected) if entry else []
            if entry and i in force and entry.source_id:
                rejected.append(entry.source_id)
            try:
                new_entry = self._download_best_match(query, output_dir, i, set(rejected))
            except Exception as e:
                logger.error(f"Scène {i} : aucun visuel pour « {query} » ({e})")
                failures.append(f"scène {i} ({query})")
                continue
            if existing and existing.name != new_entry.file:
                existing.unlink()
            new_entry.rejected = rejected
            index[str(i)] = new_entry
            paths.append(output_dir / new_entry.file)

        self._save_index(output_dir, index)
        logger.info(f"Visuals: {len(scenes) - reused - len(failures)} téléchargés, {reused} réutilisés")
        if failures:
            raise RuntimeError(
                "Visuels manquants : " + ", ".join(failures)
                + ". Modifiez visual_query dans script.json ou déposez une image dans visuals/, puis relancez resume."
            )
        return paths

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5), reraise=True)
    def _download_best_match(self, query: str, output_dir: Path, index: int, exclude: set[str]) -> VisualEntry:
        params = {
            "query": query,
            "orientation": self.settings.visuals.preferred_orientation,
            "per_page": 15,
            "size": "large",
        }
        resp = requests.get(f"{self.base_url}/search", headers=self.headers, params=params, timeout=15)
        resp.raise_for_status()
        photos = [p for p in resp.json().get("photos", []) if str(p["id"]) not in exclude]
        photos = [p for p in photos if p.get("width", 0) >= self.settings.visuals.min_width] or photos
        if not photos:
            raise LookupError(f"No photos found for query: {query}")

        photo = photos[0]
        image_url = photo["src"].get("large2x") or photo["src"]["large"]
        img_resp = requests.get(image_url, timeout=30)
        img_resp.raise_for_status()
        output_path = output_dir / f"scene_{index:02d}.jpg"
        output_path.write_bytes(img_resp.content)
        logger.info(f"Downloaded visual: {output_path.name}")
        return VisualEntry(
            query=query,
            file=output_path.name,
            source_id=str(photo["id"]),
            source_url=photo.get("url"),
            sha256=_sha256(output_path),
        )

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
