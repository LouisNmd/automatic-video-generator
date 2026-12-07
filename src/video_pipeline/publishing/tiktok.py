"""TikTok upload as a draft (Content Posting API, ``video.upload`` scope).

The video is sent to the TikTok inbox of the account; the post is finished
in the TikTok app (sound, AI-generated label, cover…). This mode does not
need the Direct Post audit, which would otherwise force posts to private.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from typing import Any

import requests
from loguru import logger

from ..config import Settings, project_path
from .base import PostContent

AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
SCOPES = "user.info.basic,video.upload"

_MAX_SINGLE = 64 * 1024 * 1024
_CHUNK = 10 * 1024 * 1024


def chunk_plan(size: int) -> tuple[int, int]:
    """Return (chunk_size, total_chunk_count) following TikTok's rules.

    Files up to 64 MB are sent in one piece. Larger files use 10 MB chunks,
    the last chunk taking the remainder.
    """
    if size <= _MAX_SINGLE:
        return size, 1
    return _CHUNK, size // _CHUNK


def code_challenge(verifier: str) -> str:
    """TikTok desktop PKCE uses the hex-encoded SHA-256 of the verifier."""
    return hashlib.sha256(verifier.encode("ascii")).hexdigest()


class TikTokPublisher:
    name = "tiktok"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.token_path = project_path(settings.publish.secrets_dir) / "tiktok_token.json"

    @property
    def redirect_uri(self) -> str:
        return f"http://localhost:{self.settings.publish.tiktok.redirect_port}/callback/"

    def authorize(self) -> None:
        """Run the desktop OAuth flow (PKCE) and store the token."""
        key, secret = self.settings.tiktok_client_key, self.settings.tiktok_client_secret
        if not key or not secret:
            raise RuntimeError("TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET manquants dans .env (voir README)")
        verifier = secrets.token_urlsafe(64)[:96]
        state = secrets.token_urlsafe(16)
        params = {
            "client_key": key,
            "response_type": "code",
            "scope": SCOPES,
            "redirect_uri": self.redirect_uri,
            "state": state,
            "code_challenge": code_challenge(verifier),
            "code_challenge_method": "S256",
        }
        code = _wait_for_code(
            f"{AUTHORIZE_URL}?{urllib.parse.urlencode(params)}", self.settings.publish.tiktok.redirect_port, state
        )
        token = self._token_request(
            {
                "client_key": key,
                "client_secret": secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": self.redirect_uri,
                "code_verifier": verifier,
            }
        )
        self._save_token(token)
        logger.success(f"TikTok autorisé, jeton enregistré dans {self.token_path}")

    def publish(self, content: PostContent) -> dict[str, str]:
        token = self._access_token()
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
        size = content.video_path.stat().st_size
        chunk_size, count = chunk_plan(size)
        init = requests.post(
            INIT_URL,
            headers=headers,
            json={
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": count,
                }
            },
            timeout=30,
        )
        data = _check(init)
        publish_id, upload_url = data["publish_id"], data["upload_url"]

        with content.video_path.open("rb") as video:
            for index in range(count):
                start = index * chunk_size
                end = size - 1 if index == count - 1 else start + chunk_size - 1
                video.seek(start)
                body = video.read(end - start + 1)
                put = requests.put(
                    upload_url,
                    headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {start}-{end}/{size}"},
                    data=body,
                    timeout=300,
                )
                put.raise_for_status()
                logger.info(f"TikTok : morceau {index + 1}/{count} envoyé")

        status = self._wait_status(headers, publish_id)
        logger.info("TikTok : brouillon envoyé, ouvrez la notification dans l'app TikTok pour finir la publication")
        return {"id": publish_id, "status": status}

    def _wait_status(self, headers: dict[str, str], publish_id: str, attempts: int = 20) -> str:
        status = "PROCESSING_UPLOAD"
        for _ in range(attempts):
            resp = requests.post(STATUS_URL, headers=headers, json={"publish_id": publish_id}, timeout=30)
            data = _check(resp)
            status = str(data.get("status", status))
            if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
                return status
            if status == "FAILED":
                raise RuntimeError(f"TikTok a refusé la vidéo : {data.get('fail_reason')}")
            time.sleep(3)
        return status

    def _access_token(self) -> str:
        if not self.token_path.exists():
            raise RuntimeError("TikTok n'est pas autorisé : lancez video-gen auth tiktok")
        token = json.loads(self.token_path.read_text(encoding="utf-8"))
        if token.get("expires_at", 0) - 60 < time.time():
            token = self._token_request(
                {
                    "client_key": self.settings.tiktok_client_key,
                    "client_secret": self.settings.tiktok_client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": token["refresh_token"],
                }
            )
            self._save_token(token)
        return str(token["access_token"])

    @staticmethod
    def _token_request(form: dict[str, str]) -> dict[str, Any]:
        resp = requests.post(
            TOKEN_URL, data=form, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30
        )
        resp.raise_for_status()
        token: dict[str, Any] = resp.json()
        if "access_token" not in token:
            raise RuntimeError(f"TikTok n'a pas renvoyé de jeton : {token}")
        token["expires_at"] = time.time() + int(token.get("expires_in", 0))
        return token

    def _save_token(self, token: dict[str, Any]) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(token), encoding="utf-8")
        self.token_path.chmod(0o600)


def _check(resp: requests.Response) -> dict[str, Any]:
    payload: dict[str, Any] = resp.json()
    error = payload.get("error", {})
    if resp.status_code != 200 or error.get("code") not in (None, "ok"):
        raise RuntimeError(f"Erreur TikTok {resp.status_code} : {error.get('code')} — {error.get('message')}")
    data: dict[str, Any] = payload.get("data", {})
    return data


def _wait_for_code(url: str, port: int, state: str) -> str:
    """Open ``url`` in the browser and wait for the OAuth redirect on localhost."""
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            result.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Autorisation reçue, vous pouvez fermer cet onglet.".encode())

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("localhost", port), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    logger.info(f"Ouverture du navigateur pour autoriser TikTok : {url}")
    webbrowser.open(url)
    thread.join(timeout=300)
    server.server_close()
    if result.get("state") != state or "code" not in result:
        raise RuntimeError(f"Autorisation TikTok échouée : {result.get('error_description') or result}")
    return result["code"]
