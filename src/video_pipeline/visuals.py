"""Visuals fetcher using Pexels API."""

from __future__ import annotations

from pathlib import Path

import requests
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings


class VisualsFetcher:
    """Fetch and download stock visuals from Pexels."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = "https://api.pexels.com/v1"
        self.headers = {"Authorization": settings.pexels_api_key}

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
    def fetch_for_scenes(self, scenes: list[dict], output_dir: Path) -> list[Path]:
        """Download one visual per scene."""
        logger.info(f"Fetching visuals for {len(scenes)} scenes")
        paths: list[Path] = []
        for i, scene in enumerate(scenes):
            query = scene.get("visual_query", "historical scene")
            path = self._download_best_match(query, output_dir / f"scene_{i:02d}.jpg")
            paths.append(path)
        return paths

    def _download_best_match(self, query: str, output_path: Path) -> Path:
        params = {
            "query": query,
            "orientation": self.settings.visuals.preferred_orientation,
            "per_page": 5,
            "size": "large",
        }
        resp = requests.get(f"{self.base_url}/search", headers=self.headers, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        photos = data.get("photos", [])
        if not photos:
            logger.warning(f"No photos found for query: {query}")
            # TODO: fallback to AI image generation or placeholder
            raise RuntimeError(f"No visuals found for: {query}")

        # Prefer portrait / high resolution
        photo = photos[0]
        image_url = photo["src"].get("large2x") or photo["src"]["large"]
        img_resp = requests.get(image_url, timeout=20)
        img_resp.raise_for_status()
        output_path.write_bytes(img_resp.content)
        logger.info(f"Downloaded visual: {output_path.name}")
        return output_path
