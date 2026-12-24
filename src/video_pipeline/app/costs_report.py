"""The "Coûts" page: every recorded API call of the working folder, totals by month, service, run and step."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.config import Settings
from ..core.costs import COSTS, CostEntry, load_entries

#: Where to compare with the real bills.
BILLING_LINKS = {
    "claude": "https://platform.claude.com/settings/billing",
    "elevenlabs": "https://elevenlabs.io/app/subscription",
    "gemini": "https://aistudio.google.com/usage",
    "wavespeed": "https://wavespeed.ai/center/billing",
    "sandai": "https://platform.sand.ai/",
}
SERVICE_LABELS = {
    "claude": "Claude",
    "elevenlabs": "ElevenLabs",
    "gemini": "Gemini",
    "wavespeed": "WaveSpeedAI (MAGI-2)",
    "sandai": "Sand AI (MAGI-2)",
}


class Total(BaseModel):
    key: str
    label: str
    usd: float
    eur: float
    calls: int


class CostsReport(BaseModel):
    month: str
    month_usd: float
    month_eur: float
    budget_eur: float
    usd_to_eur: float
    pricing_version: str
    by_service: list[Total]
    by_run: list[Total]
    by_step: list[Total]
    #: Calls matching the filters, most recent first.
    entries: list[CostEntry]
    entries_usd: float
    billing_links: dict[str, str]


def all_entries(workdir: Path) -> list[CostEntry]:
    """Calls of the working folder (outside runs) and of every run."""
    entries = load_entries(workdir / COSTS)
    output = workdir / "output"
    if output.is_dir():
        for run in output.iterdir():
            if (run / rs.MANIFEST).is_file():
                entries += load_entries(run / COSTS)
    return sorted(entries, key=lambda entry: entry.at, reverse=True)


def run_total(run_dir: Path) -> float | None:
    """Sum of a run's calls (None when nothing was recorded)."""
    entries = load_entries(run_dir / COSTS)
    return round(sum(entry.usd for entry in entries), 4) if entries else None


def _day(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def filter_entries(
    entries: list[CostEntry],
    start: date | None = None,
    end: date | None = None,
    run: str | None = None,
    service: str | None = None,
    step: str | None = None,
) -> list[CostEntry]:
    kept = []
    for entry in entries:
        day = _day(entry.at)
        if start and (day is None or day < start):
            continue
        if end and (day is None or day > end):
            continue
        if run is not None and (entry.run or "") != run:
            continue
        if service and entry.service != service:
            continue
        if step and (entry.step or "") != step:
            continue
        kept.append(entry)
    return kept


def _totals(entries: list[CostEntry], key: str, rate: float, labels: dict[str, str] | None = None) -> list[Total]:
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for entry in entries:
        name = str(getattr(entry, key) or "")
        sums[name] += entry.usd
        counts[name] += 1
    totals = [
        Total(
            key=name,
            label=(labels or {}).get(name, name or "hors run"),
            usd=round(usd, 4),
            eur=round(usd * rate, 4),
            calls=counts[name],
        )
        for name, usd in sums.items()
    ]
    return sorted(totals, key=lambda total: -total.usd)


def report(
    workdir: Path,
    settings: Settings,
    today: date | None = None,
    start: date | None = None,
    end: date | None = None,
    run: str | None = None,
    service: str | None = None,
    step: str | None = None,
) -> CostsReport:
    today = today or date.today()
    rate = settings.pricing.usd_to_eur
    entries = all_entries(workdir)
    month = [e for e in entries if (day := _day(e.at)) and (day.year, day.month) == (today.year, today.month)]
    month_usd = sum(entry.usd for entry in month)
    filtered = filter_entries(entries, start, end, run, service, step)
    return CostsReport(
        month=f"{today.year}-{today.month:02d}",
        month_usd=round(month_usd, 4),
        month_eur=round(month_usd * rate, 4),
        budget_eur=settings.pricing.monthly_budget_eur,
        usd_to_eur=rate,
        pricing_version=settings.pricing.version,
        by_service=_totals(month, "service", rate, SERVICE_LABELS),
        by_run=_totals(entries, "run", rate),
        by_step=_totals(filtered, "step", rate),
        entries=filtered,
        entries_usd=round(sum(entry.usd for entry in filtered), 4),
        billing_links=BILLING_LINKS,
    )


class MonthService(BaseModel):
    key: str
    label: str
    eur: float
    usd: float


class MonthTotal(BaseModel):
    #: ``YYYY-MM``.
    month: str
    total_eur: float
    total_usd: float
    #: Services of the month in the order of :data:`SERVICE_LABELS` (unknown ones after, by key); empty without spend.
    by_service: list[MonthService]


class MonthlyCosts(BaseModel):
    year: int
    #: Years that have recorded spending, oldest first (the current year is always there).
    years_available: list[int]
    #: The monthly budget (``pricing.monthly_budget_eur``).
    target_eur: float
    usd_to_eur: float
    #: Always the 12 months of the year, January to December.
    months: list[MonthTotal]


def monthly(workdir: Path, settings: Settings, year: int | None = None, today: date | None = None) -> MonthlyCosts:
    """Spend per month and service over a calendar year (local time, like « month in progress »; no network).

    The current exchange rate is applied to the whole history, as everywhere on the Coûts page. A year without
    spending gives 12 empty months, never an error.
    """
    today = today or date.today()
    year = today.year if year is None else year
    rate = settings.pricing.usd_to_eur
    per: dict[tuple[int, int], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for entry in all_entries(workdir):
        day = _day(entry.at)
        if day is not None:
            per[(day.year, day.month)][entry.service] += entry.usd
    years = sorted({y for (y, _), spend in per.items() if any(spend.values())} | {today.year})
    order = list(SERVICE_LABELS)
    months: list[MonthTotal] = []
    for month in range(1, 13):
        spend = per.get((year, month), {})
        keys = sorted(
            (k for k, v in spend.items() if v), key=lambda k: (order.index(k) if k in order else len(order), k)
        )
        months.append(
            MonthTotal(
                month=f"{year}-{month:02d}",
                total_usd=round(sum(spend[k] for k in keys), 4),
                total_eur=round(sum(spend[k] for k in keys) * rate, 4),
                by_service=[
                    MonthService(
                        key=k, label=SERVICE_LABELS.get(k, k), usd=round(spend[k], 4), eur=round(spend[k] * rate, 4)
                    )
                    for k in keys
                ],
            )
        )
    return MonthlyCosts(
        year=year, years_available=years, target_eur=settings.pricing.monthly_budget_eur, usd_to_eur=rate, months=months
    )


def to_csv(entries: list[CostEntry], rate: float) -> str:
    """Calls as CSV (semicolon-separated, decimal comma: opens directly in a French Numbers/Excel)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        [
            "date",
            "run",
            "étape",
            "scène",
            "service",
            "modèle",
            "quantité",
            "montant_usd",
            "montant_eur",
            "source",
            "grille",
            "statut",
            "identifiant",
        ]
    )

    def number(value: float) -> str:
        return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", ",")

    for e in entries:
        quantity = ", ".join(f"{k}={number(v)}" for k, v in e.quantity.items())
        writer.writerow(
            [
                e.at,
                e.run or "",
                e.step or "",
                "" if e.scene is None else e.scene,
                e.service,
                e.model,
                quantity,
                number(e.usd),
                number(e.usd * rate),
                e.source,
                e.pricing_version,
                e.status,
                e.request_id or "",
            ]
        )
    return buffer.getvalue()
