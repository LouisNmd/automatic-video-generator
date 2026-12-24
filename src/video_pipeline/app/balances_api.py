"""Remaining balances at each paid provider (ticket #125): ``GET /api/balances``, ``PUT /api/balances/{service}``.

The reading is free (never written to ``costs.jsonl``), cached for a few minutes, and a failure of one provider
never breaks the others. The keys come from the keychain; the Admin key of Claude is only used to read the spend.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .. import balances as bal
from ..config import Settings
from ..costs import CostEntry, elevenlabs_usd
from ..planning import Plan
from . import keys as keystore
from . import store
from .costs_report import BILLING_LINKS, all_entries

#: A reading younger than this is reused (the page and every confirmation share it).
CACHE_SECONDS = 300.0
#: Timeout of the short read made for a confirmation that finds nothing in the cache.
PLAN_TIMEOUT = 3.0
#: Plan step → the provider that bills it (clips depend on ``clips.provider``).
STEP_SERVICE = {
    "script": "claude",
    "factcheck": "claude",
    "review": "claude",
    "motion": "claude",
    "shots": "claude",
    "suggest": "claude",
    "voice": "elevenlabs",
    "visuals": "gemini",
}


class BalanceView(BaseModel):
    service: str
    label: str
    source: Literal["real", "estimated"]
    status: str
    message: str = ""
    value: float | None = None
    unit: Literal["characters", "usd"] = "usd"
    #: The balance in euros at the rate of the settings (dollar balances only).
    eur: float | None = None
    used: float | None = None
    limit: float | None = None
    reset_at: str | None = None
    measured_at: str = ""
    entered_at: str | None = None
    entered_usd: float | None = None
    warnings: list[str] = Field(default_factory=list)
    videos_left: int | None = None
    console_url: str = ""
    #: True for Claude and Gemini: the balance is typed by the user.
    can_enter: bool = False


class BalancesView(BaseModel):
    balances: list[BalanceView]
    usd_to_eur: float
    #: Whether the optional Claude Admin key is set (never its value).
    admin_key_set: bool = False


class BalanceInput(BaseModel):
    #: The balance read on the console, in US dollars.
    usd: float = Field(ge=0)
    #: ISO time of the reading; now when absent.
    at: str | None = None


def new_session() -> requests.Session:
    """The HTTP session of the readings; the tests replace it so that no test touches the network."""
    return requests.Session()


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
        session: Callable[[], requests.Session] | None = None,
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

    def _claude(self, session: requests.Session, entries: list[CostEntry], timeout: float) -> bal.Balance:
        usd, at = self._typed("claude")
        admin = self._keys.get("ANTHROPIC_ADMIN_KEY")
        if not admin or usd is None or not at:
            return bal.estimate("claude", usd, at, entries)
        try:
            spend = bal.claude_admin_spend(session, admin, datetime.fromisoformat(at), timeout)
        except (requests.RequestException, ValueError, KeyError, TypeError):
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
            service = "sandai" if settings.clips.provider == "sandai" else "wavespeed"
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


def to_view(balance: bal.Balance, settings: Settings) -> BalanceView:
    rate = settings.pricing.usd_to_eur
    return BalanceView(
        service=balance.service,
        label=bal.LABELS[balance.service],
        source=balance.source,
        status=balance.status,
        message=balance.message,
        value=balance.value,
        unit=balance.unit,
        eur=round(balance.value * rate, 2) if balance.value is not None and balance.unit == "usd" else None,
        used=balance.used,
        limit=balance.limit,
        reset_at=balance.reset_at,
        measured_at=balance.measured_at,
        entered_at=balance.entered_at,
        entered_usd=balance.entered_usd,
        warnings=balance.warnings,
        videos_left=balance.videos_left,
        console_url=BILLING_LINKS.get(balance.service, ""),
        can_enter=balance.service in bal.ESTIMATED,
    )


def register(app: FastAPI, book: BalanceBook, settings: Callable[[], Settings]) -> None:
    @app.get("/api/balances", response_model=BalancesView)
    def get_balances(refresh: bool = False) -> BalancesView:
        """The balances (cached for five minutes; ``refresh`` reads again). Free: nothing is recorded as a cost."""
        current = settings()
        return BalancesView(
            balances=[to_view(b, current) for b in book.read(force=refresh)],
            usd_to_eur=current.pricing.usd_to_eur,
            admin_key_set=book.admin_key_set(),
        )

    @app.put("/api/balances/{service}", response_model=BalancesView)
    def put_balance(service: str, body: BalanceInput) -> BalancesView:
        if service not in bal.ESTIMATED:
            raise HTTPException(
                422, "Ce solde est lu directement chez le fournisseur : seul celui de Claude ou de Gemini se saisit."
            )
        if body.at:
            try:
                datetime.fromisoformat(body.at)
            except ValueError as e:
                raise HTTPException(422, "Date de lecture illisible.") from e
        book.enter(service, body.usd, body.at)
        return get_balances(refresh=False)
