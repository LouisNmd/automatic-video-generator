"""YouTube Shorts upload (YouTube Data API v3).

Important: Google locks to private every video uploaded by an API project
that has not passed the YouTube API compliance audit, and the lock cannot be
lifted afterwards. Request the audit before publishing publicly through the
API (see README).
"""

from __future__ import annotations

import os
from typing import Any

from loguru import logger

from ..config import Settings, data_path, secrets_path
from .base import PostContent

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


class YouTubePublisher:
    name = "youtube"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        configured = settings.publish.youtube.client_secrets
        self.client_secrets = (
            secrets_path(settings, configured) if os.getenv("VIDEO_GEN_SECRETS") else data_path(configured)
        )
        self.token_path = secrets_path(settings, "youtube_token.json")

    def authorize(self) -> None:
        """Open the browser for Google's consent screen and store the token."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not self.client_secrets.exists():
            raise FileNotFoundError(
                f"{self.client_secrets} introuvable : téléchargez le fichier JSON du client OAuth "
                "« Application de bureau » depuis Google Cloud Console (voir README)."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(self.client_secrets), SCOPES)
        credentials = flow.run_local_server(port=0)
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(credentials.to_json(), encoding="utf-8")
        logger.success(f"YouTube autorisé, jeton enregistré dans {self.token_path}")

    def _credentials(self) -> Any:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not self.token_path.exists():
            raise RuntimeError(
                "YouTube n'est pas autorisé : connectez le compte (application : Réglages › Comptes ; "
                "CLI : video-gen auth youtube)"
            )
        credentials = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)  # type: ignore[no-untyped-call]
        if not credentials.valid and credentials.refresh_token:
            credentials.refresh(Request())
            self.token_path.write_text(credentials.to_json(), encoding="utf-8")
        return credentials

    def body(self, content: PostContent) -> dict[str, Any]:
        cfg = self.settings.publish.youtube
        return {
            "snippet": {
                "title": content.title[:100],
                "description": content.caption[:5000],
                "tags": content.hashtags,
                "categoryId": cfg.category_id,
                "defaultLanguage": self.settings.project.language,
                "defaultAudioLanguage": self.settings.project.language,
            },
            "status": {
                "privacyStatus": cfg.privacy,
                "selfDeclaredMadeForKids": False,
                "containsSyntheticMedia": cfg.contains_synthetic_media,
            },
        }

    def publish(self, content: PostContent) -> dict[str, str]:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        youtube = build("youtube", "v3", credentials=self._credentials())
        request = youtube.videos().insert(
            part="snippet,status",
            body=self.body(content),
            media_body=MediaFileUpload(str(content.video_path), mimetype="video/mp4", chunksize=-1, resumable=True),
        )
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"YouTube : {int(status.progress() * 100)} %")
        video_id = response["id"]
        return {"id": video_id, "url": f"https://youtube.com/shorts/{video_id}"}
