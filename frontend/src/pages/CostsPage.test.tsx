import { render, screen } from "@testing-library/react";
import { BudgetGauge, costsQuery } from "./CostsPage";

test("filters become the API query", () => {
  const today = new Date(2026, 11, 8, 15);
  expect(costsQuery({ period: "month", run: null, service: "", step: "" }, today)).toBe("?start=2026-12-01");
  expect(costsQuery({ period: "all", run: "", service: "gemini", step: "visuals" }, today)).toBe(
    "?run=&service=gemini&step=visuals",
  );
  expect(costsQuery({ period: "all", run: null, service: "", step: "" }, today)).toBe("");
});

test("the gauge compares the month with the budget", () => {
  render(<BudgetGauge spent={45} budget={50} />);
  const meter = screen.getByRole("meter", { name: "Budget du mois" });
  expect(meter.textContent).toContain("90 %");
  expect(meter.querySelector(".gauge-near")).toBeTruthy();
});
