import { useEffect, useState } from "react";
import { type MonthlyCosts } from "../../api/client";
import { formatEur } from "../../format";
import { Button } from "../../ui/Button";
import { monthlyCosts } from "../../api/costs";

/** One token per service (tokens.css, for both modes); the month total is also written, never colour alone. */
export const SERVICE_COLORS: Record<string, string> = {
  claude: "var(--chart-claude)",
  elevenlabs: "var(--chart-elevenlabs)",
  gemini: "var(--chart-gemini)",
  wavespeed: "var(--chart-wavespeed)",
  sandai: "var(--chart-sandai)",
};
const OTHER_COLOR = "var(--chart-other)";
const OVER_COLOR = "var(--err)";
const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

const W = 760;
const H = 340;
const LEFT = 56;
const RIGHT = 12;
const TOP = 24;
const BOTTOM = 36;

/** The top of the scale: at least the target × 1.2 (the target line is always visible), else the highest month. */
export function chartMax(target: number, totals: number[]): number {
  const raw = Math.max(target * 1.2, ...totals, 1);
  // Rounded to 4 equal steps of 5, 10, 25 or 50 € so that the graduations are round numbers.
  const step = raw <= 100 ? 20 : raw <= 200 ? 40 : raw <= 400 ? 100 : 200;
  return Math.ceil(raw / step) * step;
}

const tickValues = (max: number) => {
  const step = max / 4;
  return [0, 1, 2, 3, 4].map((i) => i * step);
};

/** The sentence under the cursor: gap to the target. */
export function gapText(total: number, target: number): string {
  const gap = total - target;
  return gap > 0 ? `${formatEur(gap)} au-dessus de la cible` : `${formatEur(-gap)} sous la cible`;
}

/**
 * Spend per month over a calendar year, stacked by service, with the target as a dotted line (#131). Hand-drawn SVG:
 * no dependency. `current` is the month (YYYY-MM) shown in bold; months after it have no bar.
 */
export function MonthlyChart({ data, current }: { data: MonthlyCosts; current: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const months = data.months ?? [];
  const max = chartMax(data.target_eur, months.map((m) => m.total_eur));
  const plotW = W - LEFT - RIGHT;
  const plotH = H - TOP - BOTTOM;
  const slot = plotW / 12;
  const barW = slot * 0.6;
  const y = (value: number) => TOP + plotH - (value / max) * plotH;
  const over = months.filter((m) => m.total_eur > data.target_eur).length;
  const services = Array.from(
    new Map(months.flatMap((m) => (m.by_service ?? []).map((s) => [s.key, s.label] as const))).entries(),
  );
  const summary = `Dépenses de ${data.year} mois par mois en euros, par service, cible ${formatEur(data.target_eur)} par mois : ${over} mois au-dessus de la cible.`;
  const shown = hover !== null ? months[hover] : null;

  return (
    <div className="monthly-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary} width="100%">
        {tickValues(max).map((value) => (
          <g key={value}>
            <line x1={LEFT} x2={W - RIGHT} y1={y(value)} y2={y(value)} style={{ stroke: "var(--line)" }} strokeWidth={1} />
            <text x={LEFT - 6} y={y(value) + 4} textAnchor="end" fontSize={12} style={{ fill: "var(--muted)" }}>
              {Math.round(value)} €
            </text>
          </g>
        ))}
        {months.map((month, i) => {
          const x = LEFT + slot * i + (slot - barW) / 2;
          const isCurrent = month.month === current;
          const future = month.month > current;
          const overTarget = month.total_eur > data.target_eur;
          let stacked = 0;
          return (
            <g
              key={month.month}
              data-month={month.month}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              onClick={() => setHover(hover === i ? null : i)}
            >
              <rect x={LEFT + slot * i} y={TOP} width={slot} height={plotH} fill="transparent" />
              {!future && month.total_eur > 0 ? (
                <>
                  {(month.by_service ?? []).map((service) => {
                    const top = y(stacked + service.eur);
                    const height = y(stacked) - top;
                    stacked += service.eur;
                    return (
                      <rect key={service.key} data-service={service.key} x={x} y={top} width={barW} height={height} style={{ fill: SERVICE_COLORS[service.key] ?? OTHER_COLOR }} />
                    );
                  })}
                  {overTarget ? (
                    <rect data-over="true" x={x} y={y(month.total_eur)} width={barW} height={y(0) - y(month.total_eur)} fill="none" style={{ stroke: OVER_COLOR }} strokeWidth={2.5} />
                  ) : null}
                  <text x={x + barW / 2} y={y(month.total_eur) - 5} textAnchor="middle" fontSize={12} fontWeight={overTarget ? 700 : 400} style={{ fill: overTarget ? OVER_COLOR : "var(--text)" }}>
                    {formatEur(month.total_eur)}
                  </text>
                </>
              ) : null}
              <text x={x + barW / 2} y={H - 14} textAnchor="middle" fontSize={12} fontWeight={isCurrent ? 700 : 400} style={{ fill: "var(--text)" }}>
                {MONTHS[i]}
              </text>
              <title>
                {`${MONTHS[i]} ${data.year} : ${formatEur(month.total_eur)}${(month.by_service ?? []).map((s) => `, ${s.label} ${formatEur(s.eur)}`).join("")}`}
              </title>
            </g>
          );
        })}
        <line data-testid="target-line" x1={LEFT} x2={W - RIGHT} y1={y(data.target_eur)} y2={y(data.target_eur)} style={{ stroke: OVER_COLOR }} strokeWidth={1.5} strokeDasharray="6 4" />
        <text x={W - RIGHT} y={y(data.target_eur) - 5} textAnchor="end" fontSize={12} style={{ fill: OVER_COLOR }}>
          Cible : {formatEur(data.target_eur)}
        </text>
      </svg>
      {shown ? (
        <div className="chart-tooltip small" role="status">
          <strong>
            {MONTHS[hover ?? 0]} {data.year}
          </strong>{" "}
          : {formatEur(shown.total_eur)} ({gapText(shown.total_eur, data.target_eur)})
          <ul>
            {(shown.by_service ?? []).map((s) => (
              <li key={s.key}>
                {s.label} : {formatEur(s.eur)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ul className="legend small" aria-label="Légende des services">
        {services.map(([key, label]) => (
          <li key={key}>
            <span className="swatch" style={{ background: SERVICE_COLORS[key] ?? OTHER_COLOR }} aria-hidden="true" /> {label}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** « Dépenses par mois » : the chart with the arrows to go through the years. */
export function MonthlyCostsChart({ now = new Date() }: { now?: Date }) {
  const thisYear = now.getFullYear();
  const [year, setYear] = useState(thisYear);
  const [data, setData] = useState<MonthlyCosts | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    monthlyCosts(year).then(
      (loaded) => {
        setData(loaded);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [year]);

  const years = data?.years_available ?? [thisYear];
  const oldest = years[0] ?? thisYear;
  const current = `${thisYear}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  return (
    <section className="card" aria-label="Dépenses par mois">
      <h3>Dépenses par mois</h3>
      <div className="year-nav">
        <Button aria-label="Année précédente" disabled={year <= oldest} onClick={() => setYear(year - 1)}>
          ◀
        </Button>
        <strong>{year}</strong>
        <Button aria-label="Année suivante" disabled={year >= thisYear} onClick={() => setYear(year + 1)}>
          ▶
        </Button>
      </div>
      {error ? <p className="error small">{error}</p> : null}
      {data ? <MonthlyChart data={data} current={current} /> : null}
      <p className="muted small">
        Dépenses enregistrées par l'app (conversion au taux actuel). Les usages de vos clés hors de l'app et les
        abonnements ne sont pas comptés.
      </p>
    </section>
  );
}
