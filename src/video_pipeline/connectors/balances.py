"""What is left at each paid provider (ticket #125): real balances where an API gives one, an estimate elsewhere.

- **ElevenLabs** and **WaveSpeedAI**: real, read with the key already used for the work.
- **Claude** and **Gemini**: no API gives a prepaid balance, so the balance read on the console is typed once and the
  costs recorded since are subtracted. For Claude, an optional Admin key replaces the local costs with the real
  spend (legacy cost report: the newer Analytics API is for Claude Enterprise only, and the Admin API does not exist
  for individual accounts).

Reading a balance is free and is never recorded in ``costs.jsonl``. Every failure becomes a status with a French
message for that provider alone; nothing here raises to the caller.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import requests
from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from ..core.costs import CostEntry

#: Short timeout: reading a balance must never make a page or a confirmation wait.
TIMEOUT = 8.0
ELEVENLABS_URL = "https://api.elevenlabs.io/v1/user/subscription"
#: The docs list two paths; the first one is tried, the second when it answers 404.
WAVESPEED_URLS = (
    "https://api.wavespeed.ai/api/v3/balance",
    "https://api.wavespeed.ai/api/v3/account/balance",
)
ANTHROPIC_COST_URL = "https://api.anthropic.com/v1/organizations/cost_report"
ANTHROPIC_VERSION = "2023-06-01"
#: A typed balance older than this is reminded as old.
STALE_DAYS = 30
#: Videos left are only given with this many paid videos of history.
MIN_VIDEOS_HISTORY = 3

ESTIMATED = ("claude", "gemini")
SERVICES = ("elevenlabs", "wavespeed", "claude", "gemini")
LABELS = {"elevenlabs": "ElevenLabs", "wavespeed": "WaveSpeedAI", "claude": "Claude", "gemini": "Gemini"}
#: Cost-entry service names counted for each balance.
ENTRY_SERVICES = {
    "elevenlabs": ("elevenlabs",),
    "wavespeed": ("wavespeed",),
    "claude": ("claude",),
    "gemini": ("gemini",),
}
Status = Literal["ok", "missing_key", "denied", "error", "not_entered"]


@dataclass
class Balance:
    service: str
    source: Literal["real", "estimated"]
    status: Status = "ok"
    #: French sentence for what the status means (what to do next).
    message: str = ""
    #: Remaining amount: characters for ElevenLabs, US dollars for the others. None when unknown.
    value: float | None = None
    unit: Literal["characters", "usd"] = "usd"
    #: ElevenLabs: used and limit characters, and the next reset (ISO time).
    used: float | None = None
    limit: float | None = None
    reset_at: str | None = None
    #: When the amount was measured (ISO) and, for an estimate, when the balance was typed.
    measured_at: str = ""
    entered_at: str | None = None
    entered_usd: float | None = None
    warnings: list[str] = field(default_factory=list)
    #: Rough number of videos left at the average cost of the videos already paid; None without history.
    videos_left: int | None = None


#: What a reading needs from the HTTP library, for the callers outside the connectors.
Session = requests.Session
NetworkError = requests.RequestException


def new_session() -> requests.Session:
    return requests.Session()


def _now() -> datetime:
    return datetime.now().astimezone()


@retry(
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    stop=stop_after_attempt(2),
    wait=wait_fixed(0.5),
    reraise=True,
)
def _get(session: requests.Session, url: str, timeout: float = TIMEOUT, **kwargs: Any) -> requests.Response:
    """One GET with a short timeout; a network failure is tried once more, never more."""
    return session.get(url, timeout=timeout, **kwargs)


def _failure(service: str, source: Literal["real", "estimated"], error: Exception) -> Balance:
    logger.warning(f"Solde {LABELS[service]} illisible : {type(error).__name__}")
    return Balance(
        service,
        source,
        "error",
        f"{LABELS[service]} n'a pas répondu (réseau ou délai dépassé) : réessayez avec « Actualiser ».",
        measured_at=_now().isoformat(timespec="seconds"),
    )


def elevenlabs(session: requests.Session, key: str, timeout: float = TIMEOUT) -> Balance:
    """Characters left in the current period, from ``GET /v1/user/subscription`` (real)."""
    if not key:
        return Balance(
            "elevenlabs",
            "real",
            "missing_key",
            "Ajoutez votre clé ElevenLabs (Réglages › Clés API).",
            unit="characters",
        )
    try:
        answer = _get(session, ELEVENLABS_URL, timeout, headers={"xi-api-key": key})
    except requests.RequestException as e:
        return _failure("elevenlabs", "real", e)
    if answer.status_code in (401, 403):
        return Balance(
            "elevenlabs",
            "real",
            "denied",
            "ElevenLabs refuse la lecture de l'abonnement avec cette clé : sur elevenlabs.io, ouvrez les permissions "
            "de la clé et autorisez la lecture de l'utilisateur (abonnement), ou créez une clé sans restriction.",
            unit="characters",
        )
    try:
        body = answer.json()
        used, limit = float(body["character_count"]), float(body["character_limit"])
    except (ValueError, KeyError, TypeError):
        return Balance(
            "elevenlabs",
            "real",
            "error",
            "Réponse inattendue d'ElevenLabs : le solde est illisible.",
            unit="characters",
        )
    reset = body.get("next_character_count_reset_unix")
    reset_at = (
        datetime.fromtimestamp(reset, timezone.utc).isoformat(timespec="seconds")
        if isinstance(reset, int | float)
        else None
    )
    return Balance(
        "elevenlabs",
        "real",
        value=max(limit - used, 0.0),
        unit="characters",
        used=used,
        limit=limit,
        reset_at=reset_at,
        measured_at=_now().isoformat(timespec="seconds"),
    )


def elevenlabs_tier(session: requests.Session, key: str, timeout: float = TIMEOUT) -> str:
    """The subscription tier (``free``, ``starter``, ``creator``…) from ``GET /v1/user/subscription``, or an
    empty string: no key, a refused reading or a network failure never raises (they only mean « unknown »)."""
    if not key:
        return ""
    try:
        answer = _get(session, ELEVENLABS_URL, timeout, headers={"xi-api-key": key})
        tier = answer.json().get("tier") if answer.status_code == 200 else ""
    except (requests.RequestException, ValueError, AttributeError):
        return ""
    return tier.strip().lower() if isinstance(tier, str) else ""


def wavespeed(session: requests.Session, key: str, timeout: float = TIMEOUT) -> Balance:
    """The USD balance of the account (real)."""
    if not key:
        return Balance("wavespeed", "real", "missing_key", "Ajoutez votre clé WaveSpeedAI (Réglages › Clés API).")
    answer: requests.Response | None = None
    try:
        for url in WAVESPEED_URLS:
            answer = _get(session, url, timeout, headers={"Authorization": f"Bearer {key}"})
            if answer.status_code != 404:
                break
    except requests.RequestException as e:
        return _failure("wavespeed", "real", e)
    assert answer is not None
    if answer.status_code in (401, 403):
        return Balance(
            "wavespeed", "real", "denied", "WaveSpeedAI refuse cette clé : vérifiez-la (Réglages › Clés API)."
        )
    try:
        value = float(answer.json()["data"]["balance"])
    except (ValueError, KeyError, TypeError):
        return Balance("wavespeed", "real", "error", "Réponse inattendue de WaveSpeedAI : le solde est illisible.")
    return Balance("wavespeed", "real", value=value, measured_at=_now().isoformat(timespec="seconds"))


def spend_since(entries: list[CostEntry], services: tuple[str, ...], since: datetime) -> float:
    """Dollars recorded for ``services`` from ``since`` on (earlier entries and other services are ignored)."""
    total = 0.0
    for entry in entries:
        if entry.service not in services:
            continue
        try:
            at = datetime.fromisoformat(entry.at)
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.astimezone()
        if at >= since:
            total += entry.usd
    return total


def claude_admin_spend(session: requests.Session, admin_key: str, since: datetime, timeout: float = TIMEOUT) -> float:
    """Real Claude spend in USD over the whole days after the one of ``since`` (legacy Admin cost report).

    The report is cut in UTC days, so the day of the typed balance cannot be split: it is left out here and the
    local journal covers it (see :func:`estimate`). Raises ``requests.RequestException`` or ``ValueError``.
    """
    first = (since.astimezone(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    cents = 0.0
    page: str | None = None
    for _ in range(12):
        params: dict[str, Any] = {"starting_at": first.strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 31}
        if page:
            params["page"] = page
        answer = _get(
            session,
            ANTHROPIC_COST_URL,
            timeout,
            headers={"x-api-key": admin_key, "anthropic-version": ANTHROPIC_VERSION},
            params=params,
        )
        if answer.status_code != 200:
            raise ValueError(f"HTTP {answer.status_code}")
        body = answer.json()
        for bucket in body["data"]:
            for result in bucket.get("results") or []:
                cents += float(result["amount"])
        page = body.get("next_page")
        if not body.get("has_more") or not page:
            break
    return cents / 100.0


def estimate(
    service: str,
    entered_usd: float | None,
    entered_at: str | None,
    entries: list[CostEntry],
    *,
    admin_spend: float | None = None,
    admin_error: str | None = None,
    now: datetime | None = None,
) -> Balance:
    """Balance typed minus what was spent since (estimated).

    With ``admin_spend`` (Claude with an Admin key), the real spend of the days after the typed one replaces the
    local costs of those days; the local costs of the typing day itself, after the typing time, are still counted
    (the report cannot cut a day). Without it, every local cost recorded since the typing time is subtracted.
    """
    now = now or _now()
    if entered_usd is None or not entered_at:
        return Balance(
            service,
            "estimated",
            "not_entered",
            "Saisissez le solde affiché sur la console pour suivre ce qu'il reste.",
        )
    try:
        since = datetime.fromisoformat(entered_at)
    except ValueError:
        return Balance(service, "estimated", "not_entered", "Date de saisie illisible : saisissez de nouveau le solde.")
    if since.tzinfo is None:
        since = since.astimezone()
    services = ENTRY_SERVICES[service]
    warnings = [
        "Estimation : les appels faits avec la même clé hors de l'app ne sont pas comptés.",
    ]
    if admin_error:
        warnings.append(admin_error)
    if admin_spend is not None:
        next_day = (since.astimezone(timezone.utc) + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        same_day = spend_since(entries, services, since) - spend_since(entries, services, next_day)
        spent = admin_spend + max(same_day, 0.0)
        warnings.append(
            "Dépenses réelles de l'API Admin dès le lendemain du jour de saisie ; ce jour-là vient du journal de "
            "l'app (le rapport est découpé par jour UTC)."
        )
    else:
        spent = spend_since(entries, services, since)
    if (now - since).days > STALE_DAYS:
        warnings.append(
            f"Solde saisi il y a {(now - since).days} jours : relisez-le sur la console pour repartir d'un chiffre sûr."
        )
    return Balance(
        service,
        "estimated",
        value=round(entered_usd - spent, 4),
        measured_at=now.isoformat(timespec="seconds"),
        entered_at=entered_at,
        entered_usd=entered_usd,
        warnings=warnings,
    )


def average_video_cost(entries: list[CostEntry], services: tuple[str, ...]) -> float | None:
    """Mean spend per run (USD) at ``services`` over the runs that paid for them; None under the minimum history."""
    per_run: dict[str, float] = defaultdict(float)
    for entry in entries:
        if entry.run and entry.service in services and entry.usd > 0:
            per_run[entry.run] += entry.usd
    if len(per_run) < MIN_VIDEOS_HISTORY:
        return None
    return sum(per_run.values()) / len(per_run)


def with_videos_left(balance: Balance, entries: list[CostEntry], usd_per_unit: float | None = None) -> Balance:
    """Fills ``videos_left`` from the average cost of a video at that service (characters via ``usd_per_unit``)."""
    if balance.value is None or balance.status != "ok":
        return balance
    average = average_video_cost(entries, ENTRY_SERVICES[balance.service])
    if not average:
        return balance
    remaining_usd = balance.value * usd_per_unit if balance.unit == "characters" and usd_per_unit else balance.value
    if balance.unit == "characters" and not usd_per_unit:
        return balance
    balance.videos_left = max(int(remaining_usd // average), 0)
    return balance
