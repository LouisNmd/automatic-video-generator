"""Remaining balances at each paid provider (ticket #125): ``GET /api/balances``, ``PUT /api/balances/{service}``.

The reading is free (never written to ``costs.jsonl``), cached for a few minutes, and a failure of one provider
never breaks the others. The keys come from the keychain; the Admin key of Claude is only used to read the spend.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ...connectors import balances as bal
from ...core.config import Settings
from ..balance_book import BalanceBook
from ..costs_report import BILLING_LINKS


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
