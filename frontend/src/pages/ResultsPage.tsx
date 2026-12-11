import { useEffect, useState } from "react";
import { api, type ResultsList } from "../api/client";
import { VariantComparison } from "../components/VariantComparison";
import { METRIC_LABELS, metricText } from "../statsLabels";

/** Every published video with its last reading (files only: this page uses no network). */
export function ResultsPage() {
  const [list, setList] = useState<ResultsList | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<ResultsList>("/api/stats/results").then(setList, (e: Error) => setError(e.message));
  }, []);

  return (
    <section>
      <header className="page-header">
        <h2>Résultats</h2>
      </header>
      <p className="muted small">
        Chiffres relevés par les API de YouTube et d'Instagram (rien n'est saisi à la main ; TikTok n'est pas mesuré).
        Ouvrez une vidéo pour actualiser ses chiffres.
      </p>
      {error ? <p className="error">{error}</p> : null}
      {list && list.runs.length === 0 ? <p className="muted">Aucune vidéo publiée à mesurer pour l'instant.</p> : null}
      {list ? <VariantComparison list={list} /> : null}
      {list?.runs.map((run) => (
        <section className="card" key={run.run}>
          <h3>
            <a href={`#/run/${encodeURIComponent(run.run)}`}>{run.title || run.run}</a>
          </h3>
          {run.measured.map((platform) => {
            const entry = run.platforms[platform];
            return (
              <div key={platform}>
                <h4>{entry.label}</h4>
                {entry.status === "ok" ? (
                  <ul className="metrics-inline">
                    {(entry.shown ?? []).map((name) => (
                      <li key={name}>
                        {METRIC_LABELS[name] ?? name} : {metricText(entry.metrics?.[name])}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted small">{entry.message || "Pas encore relevé : ouvrez la vidéo."}</p>
                )}
              </div>
            );
          })}
        </section>
      ))}
    </section>
  );
}
