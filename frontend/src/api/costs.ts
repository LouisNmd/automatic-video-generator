import { api, json, type BalancesView, type CostsReport, type MonthlyCosts } from "./client";

export const costsReport = (query = "") => api<CostsReport>(`/api/costs${query}`);
export const runCosts = (run: string) => costsReport(`?run=${encodeURIComponent(run)}`);
export const costsCsvUrl = (query: string) => `/api/costs.csv${query}`;
export const monthlyCosts = (year: number | string) => api<MonthlyCosts>(`/api/costs/monthly?year=${year}`);
export const balances = (refresh = false) => api<BalancesView>(`/api/balances${refresh ? "?refresh=true" : ""}`);
export const setBalance = (service: string, usd: number | null) =>
  api<BalancesView>(`/api/balances/${service}`, json("PUT", { usd }));
