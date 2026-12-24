"""What the videos cost."""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from fastapi.responses import (
    PlainTextResponse,
)

from ..context import (
    Api,
    require_workdir,
)
from ..costs_report import CostsReport, MonthlyCosts, monthly, report, to_csv


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/costs", response_model=CostsReport)
    def costs(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> CostsReport:
        return report(require_workdir(), api.settings(), start=start, end=end, run=run, service=service, step=step)

    @app.get("/api/costs/monthly", response_model=MonthlyCosts)
    def costs_monthly(year: int | None = None) -> MonthlyCosts:
        """Spend per month and service over a calendar year, in euros (local files only, no network)."""
        return monthly(require_workdir(), api.settings(), year)

    @app.get("/api/costs.csv", response_class=PlainTextResponse)
    def costs_csv(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> PlainTextResponse:
        settings = api.settings()
        data = report(require_workdir(), settings, start=start, end=end, run=run, service=service, step=step)
        return PlainTextResponse(
            "\ufeff" + to_csv(data.entries, settings.pricing.usd_to_eur),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="couts-video-generator.csv"'},
        )
