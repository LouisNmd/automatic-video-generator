import { Spinner } from "../../ui/Spinner";
import { useEffect, useMemo, useState } from "react";
import { BalancesBlock } from "./BalancesBlock";
import { MonthlyCostsChart } from "./MonthlyCostsChart";
import { type CostEntry, type CostsReport } from "../../api/client";
import { STEP_LABELS, formatDate, formatEur, formatUsd } from "../../format";
import { LinkButton } from "../../ui/Button";
import { Select } from "../../ui/inputs";
import { Panel } from "../../ui/Panel";
import { Table } from "../../ui/Table";
import { costsCsvUrl, costsReport } from "../../api/costs";

type Period = "month" | "30d" | "all";

export interface Filters {
  period: Period;
  run: string | null;
  service: string;
  step: string;
}

const iso = (d: Date) => d.toISOString().slice(0, 10);

/** Query string of the API for the chosen filters ("" run = calls made outside a run). */
export function costsQuery(filters: Filters, today = new Date()): string {
  const params = new URLSearchParams();
  if (filters.period === "month") params.set("start", iso(new Date(today.getFullYear(), today.getMonth(), 1, 12)));
  if (filters.period === "30d") params.set("start", iso(new Date(today.getTime() - 30 * 86_400_000)));
  if (filters.run !== null) params.set("run", filters.run);
  if (filters.service) params.set("service", filters.service);
  if (filters.step) params.set("step", filters.step);
  const text = params.toString();
  return text ? `?${text}` : "";
}

const quantityText = (entry: CostEntry) =>
  Object.entries(entry.quantity ?? {})
    .map(([k, v]) => `${k} ${v.toLocaleString("fr-FR")}`)
    .join(", ");

export function BudgetGauge({ spent, budget }: { spent: number; budget: number }) {
  const ratio = budget > 0 ? spent / budget : 0;
  const level = ratio >= 1 ? "over" : ratio >= 0.8 ? "near" : "ok";
  return (
    <div className="gauge" role="meter" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={spent} aria-label="Budget du mois">
      <div className={`gauge-bar gauge-${level}`} style={{ width: `${Math.min(100, ratio * 100)}%` }} />
      <span>
        {formatEur(spent)} sur {formatEur(budget)} ({Math.round(ratio * 100)} %)
      </span>
    </div>
  );
}

export function CostsPage() {
  const [filters, setFilters] = useState<Filters>({ period: "month", run: null, service: "", step: "" });
  const [data, setData] = useState<CostsReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const query = useMemo(() => costsQuery(filters), [filters]);

  useEffect(() => {
    costsReport(query).then(
      (report) => {
        setData(report);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [query]);

  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }));

  return (
    <section>
      <header className="page-header">
        <h2>Coûts</h2>
        <a className="button" href={costsCsvUrl(query)} download>
          Exporter en CSV
        </a>
      </header>
      <BalancesBlock />
      <MonthlyCostsChart />
      {error ? <p className="error">{error}</p> : null}
      {!data && !error ? <Spinner>Chargement…</Spinner> : null}
      {data ? (
        <>
          <section className="card">
            <h3>Mois en cours ({data.month})</h3>
            <p className="big">
              {formatEur(data.month_eur)} <span className="muted">({formatUsd(data.month_usd)})</span>
            </p>
            <BudgetGauge spent={data.month_eur} budget={data.budget_eur} />
            <Table className="totals">
              <tbody>
                {data.by_service.map((t) => (
                  <tr key={t.key}>
                    <th scope="row">{t.label}</th>
                    <td>{formatUsd(t.usd)}</td>
                    <td className="muted">{t.calls} appel(s)</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </section>

          <Panel title="Par vidéo" level={3}>
            <Table className="totals">
              <tbody>
                {data.by_run.map((t) => (
                  <tr key={t.key}>
                    <th scope="row">
                      <LinkButton onClick={() => set({ run: t.key, period: "all" })}>
                        {t.label}
                      </LinkButton>
                    </th>
                    <td>{formatUsd(t.usd)}</td>
                    <td className="muted">{t.calls} appel(s)</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>

          <Panel title="Appels" level={3}>
            <div className="filters">
              <Select aria-label="Période" value={filters.period} onChange={(e) => set({ period: e.target.value as Period })}>
                <option value="month">Mois en cours</option>
                <option value="30d">30 derniers jours</option>
                <option value="all">Tout</option>
              </Select>
              <Select
                aria-label="Vidéo"
                value={filters.run ?? "*"}
                onChange={(e) => set({ run: e.target.value === "*" ? null : e.target.value })}
              >
                <option value="*">Toutes les vidéos</option>
                {data.by_run.map((t) => (
                  <option key={t.key} value={t.key}>
                    {t.label}
                  </option>
                ))}
              </Select>
              <Select aria-label="Service" value={filters.service} onChange={(e) => set({ service: e.target.value })}>
                <option value="">Tous les services</option>
                {Object.keys(data.billing_links).map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </Select>
              <Select aria-label="Étape" value={filters.step} onChange={(e) => set({ step: e.target.value })}>
                <option value="">Toutes les étapes</option>
                {Object.entries(STEP_LABELS).map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </Select>
              <span className="muted">
                {data.entries.length} appel(s), {formatUsd(data.entries_usd)}
              </span>
            </div>
            {data.by_step.length > 1 ? (
              <p className="small muted">
                Par étape :{" "}
                {data.by_step.map((t) => `${STEP_LABELS[t.key] ?? t.label} ${formatUsd(t.usd)}`).join(" · ")}
              </p>
            ) : null}
            <Table className="calls">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Vidéo</th>
                  <th>Étape</th>
                  <th>Service</th>
                  <th>Quantité</th>
                  <th>Montant</th>
                </tr>
              </thead>
              <tbody>
                {data.entries.map((e, i) => (
                  <tr key={`${e.at}-${e.request_id ?? i}`}>
                    <td>{formatDate(e.at)}</td>
                    <td className="small">{e.run ?? "hors run"}</td>
                    <td>
                      {e.step ? (STEP_LABELS[e.step] ?? e.step) : ""}
                      {e.scene !== null && e.scene !== undefined ? ` · scène ${e.scene}` : ""}
                    </td>
                    <td>
                      {e.service}
                      <div className="muted small">{e.model}</div>
                    </td>
                    <td className="small">{quantityText(e)}</td>
                    <td>
                      {formatUsd(e.usd)}
                      <div className="muted small">
                        {e.source === "api" ? "indiqué par l'API" : "calculé d'après le tarif"}
                        {e.status === "billed_failed" ? " · échoué mais facturé" : ""}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>

          <p className="small muted">
            Montants calculés d'après la grille tarifaire du {data.pricing_version} (1 $ = {data.usd_to_eur} €) et les
            quantités renvoyées par chaque API : ils peuvent différer de la facture réelle (arrondis, caractères inclus dans
            l'abonnement ElevenLabs, changement de tarif). Factures réelles :{" "}
            {Object.entries(data.billing_links).map(([service, url], i) => (
              <span key={service}>
                {i ? " · " : ""}
                <a href={url} target="_blank" rel="noreferrer">
                  {service}
                </a>
              </span>
            ))}
          </p>
        </>
      ) : null}
    </section>
  );
}
