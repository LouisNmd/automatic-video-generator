"""The balances at each paid provider (#125): read, cached, estimated, and compared with a planned action."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..connectors import balances as bal
from ..connectors.balances import new_session as new_session
from ..core.config import Settings
from ..core.costs import CostEntry, elevenlabs_usd
from ..workflow.planning import Plan
from . import keys as keystore
from . import store
from .costs_report import all_entries

#: A reading younger than this is reused (the page and every confirmation share it).
CACHE_SECONDS = 300.0
#: Timeout of the short read made for a confirmation that finds nothing in the cache.
PLAN_TIMEOUT = 3.0
#: Plan step → the provider that bills it (clips are WaveSpeed's).
STEP_SERVICE = {
    "script": "claude",
    "factcheck": "claude",
    "review": "claude",
    "motion": "claude",
    "shots": "claude",
    "diagram": "claude",
    "suggest": "claude",
    "first_image": "claude",
    "voice": "elevenlabs",
    "visuals": "gemini",
}


class Keys:
    """Where the keys come from: the keychain (replaced in the tests)."""

    def get(self, name: str) -> str:
        try:
            return keystore.get_key(name)
        except (keystore.KeychainUnavailableError, KeyError):
            return ""


class BalanceBook:
    """Reads, caches and estimates the balances."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        workdir: Callable[[], Path | None],
        keys: Keys | None = None,
        session: Callable[[], bal.Session] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._workdir = workdir
        self._keys = keys or Keys()
        self._session = session
        self._clock = clock
        self._cache: tuple[float, list[bal.Balance]] | None = None

    def admin_key_set(self) -> bool:
        return bool(self._keys.get("ANTHROPIC_ADMIN_KEY"))

    def invalidate(self) -> None:
        self._cache = None

    def _entries(self) -> list[CostEntry]:
        workdir = self._workdir()
        return all_entries(workdir) if workdir else []

    def _typed(self, service: str) -> tuple[float | None, str | None]:
        entered = store.load_config().balances.get(service)
        return (entered.usd, entered.at) if entered else (None, None)

    def read(self, force: bool = False) -> list[bal.Balance]:
        """Every balance, from the cache when it is under five minutes old and ``force`` is not set."""
        if not force and self._cache and self._clock() - self._cache[0] < CACHE_SECONDS:
            return self._cache[1]
        found = self._fetch(set(bal.SERVICES), bal.TIMEOUT)
        self._cache = (self._clock(), found)
        return found

    def _fetch(self, services: set[str], timeout: float) -> list[bal.Balance]:
        settings = self._settings()
        entries = self._entries()
        session = (self._session or new_session)()
        price = settings.pricing.elevenlabs_per_1000_chars.get(settings.voice.elevenlabs_model, 0.08) / 1000
        found: list[bal.Balance] = []
        for service in bal.SERVICES:
            if service not in services:
                continue
            if service == "elevenlabs":
                got = bal.with_videos_left(
                    bal.elevenlabs(session, self._keys.get("ELEVENLABS_API_KEY"), timeout), entries, price
                )
            elif service == "wavespeed":
                got = bal.with_videos_left(
                    bal.wavespeed(session, self._keys.get("WAVESPEED_API_KEY"), timeout), entries
                )
            elif service == "claude":
                got = bal.with_videos_left(self._claude(session, entries, timeout), entries)
            else:
                got = bal.with_videos_left(self._estimated("gemini", entries), entries)
            found.append(got)
        return found

    def _estimated(self, service: str, entries: list[CostEntry]) -> bal.Balance:
        usd, at = self._typed(service)
        return bal.estimate(service, usd, at, entries)

    def _claude(self, session: bal.Session, entries: list[CostEntry], timeout: float) -> bal.Balance:
        usd, at = self._typed("claude")
        admin = self._keys.get("ANTHROPIC_ADMIN_KEY")
        if not admin or usd is None or not at:
            return bal.estimate("claude", usd, at, entries)
        try:
            spend = bal.claude_admin_spend(session, admin, datetime.fromisoformat(at), timeout)
        except (bal.NetworkError, ValueError, KeyError, TypeError):
            return bal.estimate(
                "claude",
                usd,
                at,
                entries,
                admin_error="La clé Admin n'a pas pu lire les dépenses réelles : estimation d'après le journal.",
            )
        return bal.estimate("claude", usd, at, entries, admin_spend=spend)

    def enter(self, service: str, usd: float, at: str | None) -> None:
        config = store.load_config()
        config.balances[service] = store.EnteredBalance(
            usd=usd, at=at or datetime.now().astimezone().isoformat(timespec="seconds")
        )
        store.save_config(config)
        self.invalidate()

    def for_plan(self, services: set[str]) -> dict[str, bal.Balance]:
        """The known balances of ``services`` for a confirmation: the cache, else a short read of those only.

        Never raises and never waits long (``PLAN_TIMEOUT``): no balance known means no alert.
        """
        try:
            if self._cache and self._clock() - self._cache[0] < CACHE_SECONDS:
                found = [b for b in self._cache[1] if b.service in services]
            else:
                found = self._fetch(services & set(bal.SERVICES), PLAN_TIMEOUT)
            return {b.service: b for b in found if b.value is not None and b.status == "ok"}
        except Exception:
            return {}


def plan_services(plan: Plan, settings: Settings) -> dict[str, float]:
    """Dollars the plan would spend at each provider."""
    spend: dict[str, float] = {}
    for item in plan.items:
        if item.step == "clips":
            service = "wavespeed"
        elif item.step in STEP_SERVICE:
            service = STEP_SERVICE[item.step]
        else:
            continue
        spend[service] = spend.get(service, 0.0) + item.usd_high
    return spend


def low_balance_warnings(plan: Plan, settings: Settings, balances: dict[str, bal.Balance]) -> list[str]:
    """French warnings for the providers whose known balance is under the planned cost. Never blocking."""
    found: list[str] = []
    for service, cost in plan_services(plan, settings).items():
        balance = balances.get(service)
        if balance is None or balance.value is None or cost <= 0:
            continue
        label = bal.LABELS[service]
        tag = " (estimé)" if balance.source == "estimated" else ""
        if balance.unit == "characters":
            model = settings.voice.elevenlabs_model
            per_char = elevenlabs_usd(settings, model, 1.0)
            needed = round(cost / per_char) if per_char else 0
            if needed > balance.value:
                found.append(
                    f"Solde ElevenLabs : {int(balance.value)} caractères ; cette voix en demande environ {needed}. "
                    "Votre quota ne suffira pas : la voix de secours gratuite prendra le relais, ou passez à un "
                    "abonnement supérieur avant de confirmer."
                )
        elif cost > balance.value:
            what = "ces clips coûtent" if service in ("wavespeed", "sandai") else "cette action coûte"
            ending = {
                "wavespeed": "Rechargez avant de confirmer, sinon les clips échoueront.",
                "gemini": "Rechargez avant de confirmer, sinon les images échoueront.",
                "claude": "Rechargez avant de confirmer, sinon les appels à Claude échoueront.",
            }.get(service, "Rechargez avant de confirmer.")
            found.append(f"Solde {label}{tag} : {_money(balance.value)} $ ; {what} environ {_money(cost)} $. {ending}")
    return found


def _money(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")
