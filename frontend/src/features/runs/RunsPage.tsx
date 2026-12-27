import { Spinner } from "../../ui/Spinner";
import { useCallback, useEffect, useState } from "react";
import { runFileUrl, type RunSummary } from "../../api/client";
import { StepBadges } from "./StepBadges";
import { PLATFORM_LABELS, formatDate, formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Badge } from "../../ui/Badge";
import { EmptyState } from "../../ui/EmptyState";
import { listRuns, openFolder } from "../../api/runs";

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
          {run.locked ? <Badge tone="attention"> tâche en cours</Badge> : null}
        </p>
        {run.error ? <p className="error">{run.error}</p> : <StepBadges steps={run.steps ?? {}} />}
        <p className="small">
          {run.has_final ? <Badge tone="ok">Vidéo finale prête</Badge> : <Badge>Pas encore montée</Badge>}
          {run.auto_label ? <Badge tone="attention">{run.auto_label}</Badge> : null}
          {(run.published ?? []).map((p) => (
            <Badge key={p.platform} tone="ok">
              {p.url ? (
                <a href={p.url} target="_blank" rel="noreferrer">
                  {PLATFORM_LABELS[p.platform] ?? p.platform}
                </a>
              ) : (
                `${PLATFORM_LABELS[p.platform] ?? p.platform} (${p.status || "envoyé"})`
              )}
            </Badge>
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
    return listRuns().then(
      (list) => {
        setRuns(list);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(load, 5000);
    return () => window.clearInterval(timer);
  }, [load]);

  return (
    <section>
      <header className="page-header">
        <h2>Vidéos</h2>
        <div className="actions">
          <Button onClick={load}>Actualiser</Button>
          <Button onClick={() => openFolder().catch((e: Error) => setError(e.message))}>
            Ouvrir dans le Finder
          </Button>
        </div>
      </header>
      <p className="muted small">
        Dossier de travail : <code>{workdir}</code>
      </p>
      {error ? <p className="error">{error}</p> : null}
      {runs === null ? <p className="muted"><Spinner>Chargement…</Spinner></p> : null}
      {runs?.length === 0 ? (
        <EmptyState title={<>Aucune vidéo dans ce dossier pour l'instant (dossier « output » vide).</>} />
      ) : null}
      <div className="run-list">{runs?.map((run) => <RunCard key={run.id} run={run} />)}</div>
    </section>
  );
}
