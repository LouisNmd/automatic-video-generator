"""Publishing accounts: YouTube (OAuth client file + token), TikTok (keys + token), Instagram (id + token).

Tokens and the YouTube client file live in ``~/Library/Application Support/Video Generator/secrets/``
(``VIDEO_GEN_SECRETS`` of the worker), never in the working folder. Keys are in the keychain.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from . import store

YOUTUBE_CLIENT = "youtube_client_secret.json"
INSTAGRAM_VALIDITY_DAYS = 60
INSTAGRAM_REMINDER_DAYS = 7


def secrets_dir() -> Path:
    return store.support_dir() / "secrets"


class Account(BaseModel):
    platform: str
    label: str
    connected: bool
    #: What is missing or what to know, in French.
    detail: str = ""
    #: Something to do soon (expired or expiring token…).
    warning: str | None = None
    #: The "Connecter" button applies (OAuth flow).
    can_connect: bool = False


def write_private(path: Path, data: bytes) -> None:
    """Owner-only file (0600): OAuth secrets must not be readable by other accounts of the Mac."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


def import_youtube_client(data: bytes) -> None:
    """Store the OAuth client file downloaded from Google Cloud Console ("Application de bureau").

    Raises:
        ValueError: if it is not a desktop OAuth client file.
    """
    try:
        content = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError("Ce fichier n'est pas un JSON valide") from e
    if not isinstance(content, dict) or "installed" not in content:
        raise ValueError(
            "Ce n'est pas un client OAuth « Application de bureau » : dans Google Cloud Console, créez un "
            "identifiant OAuth de type Application de bureau et téléchargez son JSON (voir README)."
        )
    write_private(secrets_dir() / YOUTUBE_CLIENT, data)


def instagram_reminder(saved_at: str | None, today: date | None = None) -> tuple[str | None, str | None]:
    """(detail, warning) about the 60-day validity of the Instagram token."""
    if not saved_at:
        return None, "Date du jeton inconnue : enregistrez-le à nouveau pour être prévenu avant son expiration."
    today = today or date.today()
    expires = datetime.fromisoformat(saved_at).date() + timedelta(days=INSTAGRAM_VALIDITY_DAYS)
    left = (expires - today).days
    detail = f"jeton valable jusqu'au {expires.strftime('%d/%m/%Y')}"
    if left < 0:
        return detail, "Jeton Instagram expiré : générez-en un nouveau et enregistrez-le (Clés API)."
    if left <= INSTAGRAM_REMINDER_DAYS:
        return detail, f"Le jeton Instagram expire dans {left} jour(s) : pensez à le renouveler."
    return detail, None


def accounts(keys_set: dict[str, bool], today: date | None = None) -> list[Account]:
    folder = secrets_dir()
    has_client = (folder / YOUTUBE_CLIENT).is_file()
    youtube_token = (folder / "youtube_token.json").is_file()
    youtube = Account(
        platform="youtube",
        label="YouTube",
        connected=youtube_token,
        can_connect=has_client,
        detail="connecté"
        if youtube_token
        else ("prêt à connecter" if has_client else "importez d'abord le fichier client OAuth"),
    )
    tiktok_keys = keys_set.get("TIKTOK_CLIENT_KEY") and keys_set.get("TIKTOK_CLIENT_SECRET")
    tiktok_token = (folder / "tiktok_token.json").is_file()
    tiktok = Account(
        platform="tiktok",
        label="TikTok",
        connected=tiktok_token,
        can_connect=bool(tiktok_keys),
        detail="connecté"
        if tiktok_token
        else ("prêt à connecter" if tiktok_keys else "saisissez la clé et le secret client"),
    )
    instagram_ready = bool(keys_set.get("INSTAGRAM_USER_ID") and keys_set.get("INSTAGRAM_ACCESS_TOKEN"))
    detail, warning = (None, None)
    if instagram_ready:
        detail, warning = instagram_reminder(store.load_config().instagram_token_saved_at, today)
    instagram = Account(
        platform="instagram",
        label="Instagram",
        connected=instagram_ready,
        detail=detail or "saisissez l'identifiant du compte et le jeton (Clés API)",
        warning=warning,
    )
    return [youtube, tiktok, instagram]


def disconnect(platform: str) -> None:
    name = {"youtube": "youtube_token.json", "tiktok": "tiktok_token.json"}.get(platform)
    if name is None:
        raise ValueError("Plateforme inconnue")
    (secrets_dir() / name).unlink(missing_ok=True)


def note_instagram_token(saved: bool) -> None:
    config = store.load_config()
    config.instagram_token_saved_at = datetime.now().isoformat(timespec="seconds") if saved else None
    store.save_config(config)
