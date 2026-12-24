import { Spinner } from "../../ui/Spinner";
import { useState } from "react";
import { api, json, type CostsReport } from "../../api/client";
import { AlertsButton, type Alert } from "../../components/AlertsButton";
import { BugReportButton } from "../../components/BugReportButton";
import { STEP_LABELS, formatDate, formatUsd } from "../../format";
import type { RunCtx } from "./useRun";
import { Button, LinkButton } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";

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
  // One list from the server (#228): « bloquant » is written below the header and in its stage, the rest is in the button.
  const all = detail.quality ?? [];
  const blocking = all.filter((a) => a.level === "blocking");
  const watch = all.filter((a) => a.level !== "blocking");
  /** Opens the stage of an alert and, when it is about a scene, that scene (the board for the stages it draws). */
  const open = (alert: Alert) => {
    const scene = alert.scene ?? null;
    const inBoard = r.boardMode && scene !== null && ["keyframes", "clips", "assemble"].includes(alert.stage);
    const target = inBoard || alert.stage === "clips" ? "keyframes" : alert.stage;
    void r.go(target).then(() => {
      if (scene !== null) r.setFocusScene({ index: scene, seq: Date.now() });
    });
  };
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
        <Disclosure onToggle={loadSpent} title={<>
            Dépensé : <strong>{spent !== null && spent !== undefined ? formatUsd(spent) : "aucun appel"}</strong>
          </>}>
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
              <p className="small muted"><Spinner>Chargement…</Spinner></p>
            )}
            <p className="small">
              <a href="#/couts">Voir la page Coûts</a>
            </p>
          </div>
        </Disclosure>
        <AlertsButton alerts={watch} blocking={blocking.length} stageLabel={r.labelOf} onOpen={open} />
        <BugReportButton run={r.id} scene={r.inBoard ? r.sceneIndex : null} />
        <Disclosure title="⋯" summaryProps={{ "aria-label": "Autres options de la vidéo" }}>
          <div className="run-pop">
            <Button onClick={() => api("/api/app/open", json("POST", { run: detail.id })).catch((e: Error) => r.setActionError(e.message))}>Ouvrir dans le Finder</Button>
            <p className="small muted">
              {detail.topic} · {formatDate(detail.created_at)}
              <br />
              <code>{detail.id}</code>
            </p>
          </div>
        </Disclosure>
      </header>
      {blocking.length || (detail.problems ?? []).length ? (
        <div className="run-notices small">
          {blocking.map((alert) => (
            <p key={`${alert.stage}-${alert.message}`} className="error">
              <strong>À corriger · </strong>
              {alert.message}{" "}
              <LinkButton className="small" onClick={() => open(alert)}>
                Ouvrir l'étape
              </LinkButton>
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
