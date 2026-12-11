"""Instagram Graph (Instagram Login), read-only: recent Reels and their insights. Needs a professional account."""

from __future__ import annotations

from typing import Any

import requests

from .models import INSTAGRAM_METRICS, Candidate

API = "https://graph.instagram.com"
TIMEOUT = 30
PROFESSIONAL = {"BUSINESS", "MEDIA_CREATOR", "CREATOR"}


class InstagramError(RuntimeError):
    """The API refused or answered something unusable (French message)."""


class ProAccountRequired(InstagramError):
    """The account is a personal one: the insights exist only for a creator or business account."""


class InstagramTokenExpired(InstagramError):
    """The access token is no longer accepted."""


class InstagramStats:
    def __init__(self, session: requests.Session, access_token: str) -> None:
        self.session = session
        self.token = access_token

    def _get(self, path: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        reply = self.session.get(f"{API}/{path}", params={**params, "access_token": self.token}, timeout=TIMEOUT)
        try:
            body = reply.json()
        except ValueError:
            body = {}
        return reply.status_code, body if isinstance(body, dict) else {}

    def check_account(self) -> None:
        """Raises :class:`ProAccountRequired` for a personal account, :class:`InstagramTokenExpired` for a bad token."""
        status, body = self._get("me", {"fields": "account_type"})
        if status in (400, 401) and "error" in body:
            raise InstagramTokenExpired("L'accès Instagram n'est plus valable : reconnectez Instagram.")
        if status != 200:
            raise InstagramError(f"Instagram a refusé la lecture du compte (code {status}).")
        if str(body.get("account_type") or "").upper() not in PROFESSIONAL:
            raise ProAccountRequired(
                "Instagram : les statistiques nécessitent un compte professionnel (créateur ou entreprise)."
            )

    def recent_reels(self, limit: int = 30) -> list[Candidate]:
        status, body = self._get(
            "me/media", {"fields": "id,caption,timestamp,permalink,media_product_type", "limit": limit}
        )
        if status != 200:
            raise InstagramError(f"Instagram a refusé la liste des publications (code {status}).")
        return [
            Candidate(
                id=str(item.get("id") or ""),
                title=str(item.get("caption") or "").strip().splitlines()[0][:120]
                if str(item.get("caption") or "").strip()
                else "",
                published_at=str(item.get("timestamp") or ""),
                url=str(item.get("permalink") or ""),
            )
            for item in body.get("data") or []
            if isinstance(item, dict) and item.get("id") and item.get("media_product_type") in (None, "REELS")
        ]

    def metrics(self, media_id: str) -> dict[str, float | None]:
        """Every insight asked for; one that is absent, renamed or refused (Meta marks some « en développement »)
        is None, never an error."""
        status, body = self._get(f"{media_id}/insights", {"metric": ",".join(INSTAGRAM_METRICS)})
        if status == 200:
            return _read(body)
        result: dict[str, float | None] = {}
        for name in INSTAGRAM_METRICS:
            single_status, single = self._get(f"{media_id}/insights", {"metric": name})
            result[name] = _read(single).get(name) if single_status == 200 else None
        return result


def _read(body: dict[str, Any]) -> dict[str, float | None]:
    values: dict[str, float | None] = {name: None for name in INSTAGRAM_METRICS}
    for item in body.get("data") or []:
        if not isinstance(item, dict) or item.get("name") not in values:
            continue
        raw: Any = (item.get("total_value") or {}).get("value")
        if raw is None:
            series = item.get("values") or []
            raw = series[0].get("value") if series and isinstance(series[0], dict) else None
        values[str(item["name"])] = float(raw) if isinstance(raw, int | float) and not isinstance(raw, bool) else None
    return values
