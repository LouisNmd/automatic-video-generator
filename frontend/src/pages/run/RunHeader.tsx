import { useState } from "react";
import { api, json, type CostsReport } from "../../api/client";
import { STEP_LABELS, formatDate, formatUsd } from "../../format";
import type { RunCtx } from "./useRun";

/** The header of the « Vidéo » page, on one line: title, duration, money spent, menu (#226). */
export function RunHeader({ r }: { r: RunCtx }) {
  const { detail } = r;
  const [low, high] = detail.target_duration ?? [];
  const duration = detail.duration ?? null;
  const outOfTarget = duration !== null && low !== undefined && (duration < low || duration > high);
  const spent = detail.cost_usd;
  const [report, setReport] = useState<CostsReport | null>(null);
  const [failed, setFailed] = useState(false);
  const loadSpent = (e: React.SyntheticEvent<HTMLDetailsElement>) => {
    if (!e.currentTarget.open) return;
    setFailed(false);
    api<CostsReport>(`/api/costs?run=${encodeURIComponent(detail.id)}`).then(setReport, () => setFailed(true));
  };
  const errors = Object.entries(detail.steps ?? {}).filter(([, s]) => s.error);
  const fallback = detail.voice_engine && detail.voice_engine !== "elevenlabs" ? detail.voice_engine : null;
  return (
    <>
      <p className="small">
        <a href="#/">← Vidéos</a>
      </p>
      <header className="run-head">
        <h2 title={detail.title || detail.topic || detail.id}>{detail.title || detail.topic || detail.id}</h2>
        <span>
          Durée :{" "}
          <strong className={outOfTarget ? "error" : ""}>{duration !== null ? `${Math.round(duration)} s` : "–"}</strong>
          {low !== undefined ? <span className="muted"> (cible {low}–{high} s)</span> : null}
          {outOfTarget ? <span className="error"> · hors cible</span> : null}
        </span>
        <details onToggle={loadSpent}>
          <summary>
            Dépensé : <strong>{spent !== null && spent !== undefined ? formatUsd(spent) : "aucun appel"}</strong>
          </summary>
          <div className="run-pop">
            {failed ? <p className="error small">Détail indisponible.</p> : null}
            {report ? (
              report.by_step.length ? (
                <ul className="small">
                  {report.by_step.map((t) => (
                    <li key={t.key}>
                      {STEP_LABELS[t.key] ?? t.label} : {formatUsd(t.usd)}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="small muted">Aucun appel enregistré pour cette vidéo.</p>
              )
            ) : failed ? null : (
              <p className="small muted">Chargement…</p>
            )}
            <p className="small">
              <a href="#/couts">Voir la page Coûts</a>
            </p>
          </div>
        </details>
        <details>
          <summary aria-label="Autres options de la vidéo">⋯</summary>
          <div className="run-pop">
            <button onClick={() => api("/api/app/open", json("POST", { run: detail.id }))}>Ouvrir dans le Finder</button>
            <p className="small muted">
              {detail.topic} · {formatDate(detail.created_at)}
              <br />
              <code>{detail.id}</code>
            </p>
          </div>
        </details>
      </header>
      {fallback || errors.length || (detail.problems ?? []).length ? (
        <div className="run-notices small">
          {fallback ? <p className="warn">Voix de secours {fallback} : ElevenLabs n'a pas été utilisé.</p> : null}
          {errors.map(([name, s]) => (
            <p key={name} className="error">
              {STEP_LABELS[name] ?? name} : {s.error}
            </p>
          ))}
          {(detail.problems ?? []).map((p) => (
            <p key={p} className="error">
              {p}
            </p>
          ))}
        </div>
      ) : null}
    </>
  );
}
