"""Spend per month over a calendar year (#131): always 12 months, by service, local time, same total as the page."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from video_pipeline.app.costs_report import monthly, report
from video_pipeline.app.server import AppContext
from video_pipeline.core.config import Settings
from video_pipeline.core.costs import COSTS

from .test_app_api import client, keychain, support  # noqa: F401


def _write(workdir: Path, *rows: tuple[str, str, float]) -> None:
    lines = [json.dumps({"at": at, "service": service, "usd": usd, "model": "m"}) for at, service, usd in rows]
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / COSTS).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_twelve_months_always_with_a_split_by_service(tmp_path: Path) -> None:
    _write(
        tmp_path,
        ("2026-03-04T10:00:00", "gemini", 1.0),
        ("2026-03-05T10:00:00", "claude", 2.0),
        ("2026-03-06T10:00:00", "claude", 1.0),
        ("2026-05-01T08:00:00", "wavespeed", 4.0),
    )
    settings = Settings()
    result = monthly(tmp_path, settings, 2026, today=date(2026, 6, 15))
    assert [m.month for m in result.months] == [f"2026-{n:02d}" for n in range(1, 13)]
    march = result.months[2]
    assert [s.key for s in march.by_service] == ["claude", "gemini"], "the order of the services, not of the amounts"
    assert march.by_service[0].usd == 3.0 and march.total_usd == 4.0
    rate = settings.pricing.usd_to_eur
    assert march.total_eur == round(4.0 * rate, 4)
    assert result.months[0].total_eur == 0 and result.months[0].by_service == []
    assert result.target_eur == settings.pricing.monthly_budget_eur


def test_a_late_expense_of_the_month_stays_in_its_month(tmp_path: Path) -> None:
    _write(tmp_path, ("2026-01-31T23:30:00", "claude", 1.0), ("2026-02-01T00:10:00", "claude", 2.0))
    result = monthly(tmp_path, Settings(), 2026, today=date(2026, 6, 1))
    assert result.months[0].total_usd == 1.0 and result.months[1].total_usd == 2.0


def test_a_year_without_data_gives_twelve_empty_months_without_error(tmp_path: Path) -> None:
    _write(tmp_path, ("2026-03-04T10:00:00", "claude", 1.0))
    result = monthly(tmp_path, Settings(), 2019, today=date(2026, 6, 1))
    assert len(result.months) == 12 and all(m.total_usd == 0 and not m.by_service for m in result.months)
    assert result.year == 2019 and result.years_available == [2026]


def test_years_available_and_default_year(tmp_path: Path) -> None:
    _write(tmp_path, ("2025-11-04T10:00:00", "claude", 1.0), ("2026-03-04T10:00:00", "claude", 1.0))
    result = monthly(tmp_path, Settings(), None, today=date(2027, 1, 10))
    assert result.years_available == [2025, 2026, 2027], "the current year is always offered"
    assert result.year == 2027


def test_an_unknown_service_keeps_its_key_as_label(tmp_path: Path) -> None:
    _write(tmp_path, ("2026-03-04T10:00:00", "nouveau", 1.0), ("2026-03-04T11:00:00", "claude", 1.0))
    march = monthly(tmp_path, Settings(), 2026, today=date(2026, 6, 1)).months[2]
    assert [(s.key, s.label) for s in march.by_service] == [("claude", "Claude"), ("nouveau", "nouveau")]


def test_the_current_month_equals_the_month_shown_on_the_page(tmp_path: Path) -> None:
    today = date(2026, 6, 15)
    _write(
        tmp_path,
        ("2026-06-02T10:00:00", "claude", 1.234567),
        ("2026-06-10T10:00:00", "gemini", 0.7654321),
        ("2026-05-30T10:00:00", "claude", 9.0),
    )
    settings = Settings()
    page = report(tmp_path, settings, today=today)
    chart = monthly(tmp_path, settings, today.year, today=today).months[today.month - 1]
    assert chart.total_eur == page.month_eur and chart.total_usd == page.month_usd


def test_the_route_returns_the_year_asked_and_the_target(client: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, tmp = client
    work = tmp / "work"
    (work / "output").mkdir(parents=True)
    assert http.put("/api/app/workdir", json={"path": str(work)}).status_code == 200
    _write(work, ("2026-03-04T10:00:00", "claude", 1.0))
    body = http.get("/api/costs/monthly?year=2026").json()
    assert body["year"] == 2026 and len(body["months"]) == 12 and body["target_eur"] == 50
    assert body["months"][2]["by_service"][0]["key"] == "claude"
    assert http.get("/api/costs/monthly").json()["year"] == date.today().year
    assert len(http.get("/api/costs/monthly?year=1999").json()["months"]) == 12
