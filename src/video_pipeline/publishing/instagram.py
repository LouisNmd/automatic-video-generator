"""Instagram Reels publishing (Instagram API with Facebook Login).

Uses the resumable upload, which sends the local file directly (the
Instagram Login variant needs the video at a public URL). Requires an
Instagram professional account linked to a Facebook Page, and a long-lived
access token (see README). An app used only on your own account needs no
App Review.
"""

from __future__ import annotations

import time
from typing import Any

import requests
from loguru import logger

from ..config import Settings
from .base import PostContent


class InstagramPublisher:
    name = "instagram"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        version = settings.publish.instagram.api_version
        self.graph = f"https://graph.facebook.com/{version}"
        self.rupload = f"https://rupload.facebook.com/ig-api-upload/{version}"

    def publish(self, content: PostContent) -> dict[str, str]:
        user_id, token = self.settings.instagram_user_id, self.settings.instagram_access_token
        if not user_id or not token:
            raise RuntimeError("INSTAGRAM_USER_ID / INSTAGRAM_ACCESS_TOKEN manquants dans .env (voir README)")

        container = _json(
            requests.post(
                f"{self.graph}/{user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": content.caption[:2200],
                    "share_to_feed": "true" if self.settings.publish.instagram.share_to_feed else "false",
                    "access_token": token,
                },
                timeout=30,
            )
        )
        container_id = container["id"]

        size = content.video_path.stat().st_size
        upload = requests.post(
            f"{self.rupload}/{container_id}",
            headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
            data=content.video_path.read_bytes(),
            timeout=600,
        )
        _json(upload)
        logger.info("Instagram : vidéo envoyée, traitement en cours")

        self._wait_until_ready(container_id, token)
        published = _json(
            requests.post(
                f"{self.graph}/{user_id}/media_publish",
                data={"creation_id": container_id, "access_token": token},
                timeout=60,
            )
        )
        media_id = published["id"]
        permalink = _json(
            requests.get(f"{self.graph}/{media_id}", params={"fields": "permalink", "access_token": token}, timeout=30)
        ).get("permalink", "")
        return {"id": media_id, "url": permalink}

    def _wait_until_ready(self, container_id: str, token: str, attempts: int = 60, delay: float = 5.0) -> None:
        for _ in range(attempts):
            status = _json(
                requests.get(
                    f"{self.graph}/{container_id}",
                    params={"fields": "status_code,status", "access_token": token},
                    timeout=30,
                )
            )
            code = status.get("status_code")
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram a refusé la vidéo : {status.get('status')}")
            time.sleep(delay)
        raise TimeoutError("Instagram n'a pas fini de traiter la vidéo à temps ; réessayez plus tard")


def _json(resp: requests.Response) -> dict[str, Any]:
    payload: dict[str, Any] = resp.json()
    if resp.status_code >= 400 or "error" in payload:
        error = payload.get("error", {})
        raise RuntimeError(f"Erreur Instagram {resp.status_code} : {error.get('message', payload)}")
    return payload
