"""Google OAuth for a desktop app, read-only (ticket #103): loopback redirect with PKCE, without Google's libraries.

The user creates a Google Cloud project in « test » mode and himself as the only test user (no verification). In that
mode the consent and the refresh token expire 7 days after the consent: the app then shows « Reconnecter YouTube ».
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests

#: ``reports.query`` needs both (https://developers.google.com/youtube/analytics/reference/reports/query).
SCOPES = (
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
)
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
TIMEOUT = 30


class AuthExpired(RuntimeError):
    """The refresh token is no longer accepted (a project in test mode: 7 days): the user must connect again."""


class AuthError(RuntimeError):
    """The connection could not be made (French message)."""


@dataclass(frozen=True)
class ClientInfo:
    client_id: str
    client_secret: str
    auth_uri: str = AUTH_URI
    token_uri: str = TOKEN_URI


def parse_client(text: str) -> ClientInfo:
    """Read the client file downloaded from Google Cloud (« installed » type) or raise a French ``ValueError``."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ValueError("Ce n'est pas un fichier client Google : le contenu n'est pas du JSON.") from e
    block: Any = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(block, dict) or not block.get("client_id") or not block.get("client_secret"):
        raise ValueError(
            "Ce fichier n'est pas un client Google de type « Application de bureau » : "
            "créez un identifiant OAuth de ce type dans Google Cloud et téléchargez son fichier JSON."
        )
    return ClientInfo(
        str(block["client_id"]),
        str(block["client_secret"]),
        str(block.get("auth_uri") or AUTH_URI),
        str(block.get("token_uri") or TOKEN_URI),
    )


@dataclass(frozen=True)
class Flow:
    url: str
    state: str
    verifier: str
    redirect_uri: str


def new_flow(client: ClientInfo, port: int) -> Flow:
    """The address to open in the browser, and what must be checked when Google redirects back."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    redirect = f"http://127.0.0.1:{port}/"
    query = urlencode(
        {
            "client_id": client.client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return Flow(f"{client.auth_uri}?{query}", state, verifier, redirect)


def exchange_code(session: requests.Session, client: ClientInfo, flow: Flow, code: str) -> str:
    """The refresh token for an authorisation ``code``."""
    reply = session.post(
        client.token_uri,
        data={
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "code": code,
            "code_verifier": flow.verifier,
            "grant_type": "authorization_code",
            "redirect_uri": flow.redirect_uri,
        },
        timeout=TIMEOUT,
    )
    body = _json(reply)
    token = body.get("refresh_token")
    if reply.status_code != 200 or not token:
        raise AuthError("Google n'a pas donné d'autorisation de lecture : recommencez « Connecter YouTube ».")
    return str(token)


def refresh_access_token(session: requests.Session, client: ClientInfo, refresh_token: str) -> str:
    """A fresh access token. Raises :class:`AuthExpired` when the refresh token is refused."""
    reply = session.post(
        client.token_uri,
        data={
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=TIMEOUT,
    )
    body = _json(reply)
    if reply.status_code == 400 and body.get("error") == "invalid_grant":
        raise AuthExpired("L'autorisation YouTube a expiré (7 jours en mode test) : reconnectez YouTube.")
    if reply.status_code != 200 or not body.get("access_token"):
        raise AuthError(f"Google a refusé le renouvellement de l'accès (code {reply.status_code}).")
    return str(body["access_token"])


def _json(reply: requests.Response) -> dict[str, Any]:
    try:
        body = reply.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


class Redirect:
    """One-shot listener on 127.0.0.1 that receives Google's redirect (the browser comes back to the app)."""

    def __init__(self) -> None:
        outcome: dict[str, str] = {}
        done = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                query = parse_qs(urlparse(self.path).query)
                outcome.update({k: v[0] for k, v in query.items() if v})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<p>Connexion reçue. Vous pouvez fermer cette page et revenir à l'app.</p>".encode())
                done.set()

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self.outcome = outcome
        self._done = done

    def wait(self, timeout: float = 300.0) -> dict[str, str]:
        """Serve until the browser comes back (or ``timeout`` seconds): the redirect's query, possibly empty."""
        thread = threading.Thread(target=self._server.handle_request, daemon=True)
        thread.start()
        self._done.wait(timeout)
        self._server.server_close()
        return dict(self.outcome)
