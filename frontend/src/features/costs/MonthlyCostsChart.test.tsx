import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { MonthlyChart, MonthlyCostsChart, chartMax, gapText } from "./MonthlyCostsChart";
import type { MonthlyCosts } from "../../api/client";

afterEach(() => cleanup());

type Month = MonthlyCosts["months"][number];
const empty = (year: number): Month[] =>
  Array.from({ length: 12 }, (_, i) => ({ month: `${year}-${String(i + 1).padStart(2, "0")}`, total_eur: 0, total_usd: 0, by_service: [] }));

function data(): MonthlyCosts {
  const months = empty(2026);
  months[2] = { month: "2026-03", total_eur: 30, total_usd: 32, by_service: [{ key: "claude", label: "Claude", eur: 10, usd: 11 }, { key: "elevenlabs", label: "ElevenLabs", eur: 20, usd: 21 }] };
  months[3] = { month: "2026-04", total_eur: 62.4, total_usd: 67, by_service: [{ key: "wavespeed", label: "WaveSpeedAI (MAGI-2)", eur: 62.4, usd: 67 }] };
  return { year: 2026, years_available: [2025, 2026], target_eur: 50, usd_to_eur: 0.93, months };
}

test("renders the 12 months, stacked bars in the order of the services, and the totals written", () => {
  const { container } = render(<MonthlyChart data={data()} current="2026-06" />);
  expect(container.querySelectorAll("[data-month]")).toHaveLength(12);
  const march = container.querySelector("[data-month='2026-03']") as Element;
  expect([...march.querySelectorAll("[data-service]")].map((r) => r.getAttribute("data-service"))).toEqual(["claude", "elevenlabs"]);
  expect(march.textContent).toContain("30,00 €");
  expect(screen.getByRole("img").getAttribute("aria-label")).toContain("1 mois au-dessus de la cible");
});

test("the target line sits at the right height and its label is written", () => {
  const { container } = render(<MonthlyChart data={data()} current="2026-06" />);
  const max = chartMax(50, [30, 62.4]);
  const expected = 24 + (340 - 24 - 36) - (50 / max) * (340 - 24 - 36);
  expect(Number(container.querySelector("[data-testid=target-line]")?.getAttribute("y1"))).toBeCloseTo(expected, 5);
  expect(screen.getByText("Cible : 50,00 €")).toBeTruthy();
});

test("a month above the target has a red outline and its red total; a month below does not", () => {
  const { container } = render(<MonthlyChart data={data()} current="2026-06" />);
  expect(container.querySelector("[data-month='2026-04'] [data-over]")).toBeTruthy();
  expect(container.querySelector("[data-month='2026-03'] [data-over]")).toBeNull();
  const total = [...container.querySelectorAll("[data-month='2026-04'] text")].find((t) => t.textContent === "62,40 €");
  expect((total as SVGElement | undefined)?.style.fill).toBe("var(--err)");
});

test("the current month is in bold and future months have no bar", () => {
  const d = data();
  d.months[6] = { month: "2026-07", total_eur: 5, total_usd: 5, by_service: [{ key: "claude", label: "Claude", eur: 5, usd: 5 }] };
  const { container } = render(<MonthlyChart data={d} current="2026-06" />);
  const label = (month: string) => [...container.querySelectorAll(`[data-month='${month}'] text`)].pop();
  expect(label("2026-06")?.getAttribute("font-weight")).toBe("700");
  expect(label("2026-05")?.getAttribute("font-weight")).toBe("400");
  expect(container.querySelector("[data-month='2026-07'] [data-service]")).toBeNull();
});

test("hovering a bar shows the detail by service and the gap to the target", () => {
  const { container } = render(<MonthlyChart data={data()} current="2026-06" />);
  fireEvent.mouseEnter(container.querySelector("[data-month='2026-04']") as Element);
  const tip = screen.getByRole("status");
  expect(tip.textContent).toContain("62,40 €");
  expect(tip.textContent).toContain("12,40 € au-dessus de la cible");
  expect(tip.textContent).toContain("WaveSpeedAI (MAGI-2) : 62,40 €");
  expect(gapText(41.9, 50)).toBe("8,10 € sous la cible");
});

test("no crash when every value is zero, and the scale still shows the target", () => {
  const zero: MonthlyCosts = { year: 2026, years_available: [2026], target_eur: 50, usd_to_eur: 0.93, months: empty(2026) };
  const { container } = render(<MonthlyChart data={zero} current="2026-06" />);
  expect(container.querySelectorAll("[data-service]")).toHaveLength(0);
  expect(chartMax(50, [])).toBeGreaterThanOrEqual(60);
  expect(screen.getByText("Cible : 50,00 €")).toBeTruthy();
});

test("the arrows go through the years and ▶ is disabled on the current year", async () => {
  const urls: string[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL) => {
    urls.push(String(url));
    const year = Number(String(url).split("year=")[1]);
    return new Response(JSON.stringify({ ...data(), year, months: empty(year) }), { status: 200 });
  }) as typeof fetch;
  render(<MonthlyCostsChart now={new Date(2026, 5, 15)} />);
  await waitFor(() => expect(urls).toEqual(["/api/costs/monthly?year=2026"]));
  expect((screen.getByRole("button", { name: "Année suivante" }) as HTMLButtonElement).disabled).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Année précédente" }));
  await waitFor(() => expect(urls).toContain("/api/costs/monthly?year=2025"));
  expect((screen.getByRole("button", { name: "Année précédente" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText(/ne sont pas comptés/)).toBeTruthy();
});
