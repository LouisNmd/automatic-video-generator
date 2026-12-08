import { useCallback, useEffect, useState } from "react";
import { api, json, runFileUrl, type RunSummary } from "../api/client";
import { StepBadges } from "../components/StepBadges";
import { PLATFORM_LABELS, formatDate, formatUsd } from "../format";

export function RunCard({ run }: { run: RunSummary }) {
  return (
    <article className="run-card" aria-label={run.title ?? run.topic ?? run.id}>
      <div className="thumb">
        {run.thumbnail ? (
          <a href={`#/run/${encodeURIComponent(run.id)}`} tabIndex={-1}>
            <img src={runFileUrl(run.id, run.thumbnail)} alt="" loading="lazy" />
          </a>
        ) : (
          <span className="thumb-empty">Pas d'image</span>
        )}
      </div>
      <div className="run-body">
        <h3>
          <a href={`#/run/${encodeURIComponent(run.id)}`}>{run.title || run.topic || run.id}</a>
        </h3>
        {run.title && run.topic ? <p className="muted">{run.topic}</p> : null}
        <p className="muted small">
          {formatDate(run.created_at)} · <code>{run.id}</code>
          {run.cost_usd != null ? <> · coût {formatUsd(run.cost_usd)}</> : null}
          {run.locked ? <span className="pill pill-busy"> tâche en cours</span> : null}
        </p>
        {run.error ? <p className="error">{run.error}</p> : <StepBadges steps={run.steps ?? {}} />}
        <p className="small">
          {run.has_final ? <span className="pill pill-ok">Vidéo finale prête</span> : <span className="pill">Pas encore montée</span>}
          {(run.published ?? []).map((p) => (
            <span key={p.platform} className="pill pill-ok">
              {p.url ? (
                <a href={p.url} target="_blank" rel="noreferrer">
                  {PLATFORM_LABELS[p.platform] ?? p.platform}
                </a>
              ) : (
                `${PLATFORM_LABELS[p.platform] ?? p.platform} (${p.status || "envoyé"})`
              )}
            </span>
          ))}
        </p>
      </div>
    </article>
  );
}

export function RunsPage({ workdir }: { workdir: string }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<RunSummary[]>("/api/runs").then(
      (list) => {
        setRuns(list);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 5000);
    return () => window.clearInterval(timer);
  }, [load]);

  return (
    <section>
      <header className="page-header">
        <h2>Vidéos</h2>
        <div className="actions">
          <button onClick={load}>Actualiser</button>
          <button onClick={() => api("/api/app/open", json("POST", {})).catch((e: Error) => setError(e.message))}>
            Ouvrir dans le Finder
          </button>
        </div>
      </header>
      <p className="muted small">
        Dossier de travail : <code>{workdir}</code>
      </p>
      {error ? <p className="error">{error}</p> : null}
      {runs === null ? <p className="muted">Chargement…</p> : null}
      {runs?.length === 0 ? (
        <p className="empty">Aucune vidéo dans ce dossier pour l'instant (dossier « output » vide).</p>
      ) : null}
      <div className="run-list">{runs?.map((run) => <RunCard key={run.id} run={run} />)}</div>
    </section>
  );
}
