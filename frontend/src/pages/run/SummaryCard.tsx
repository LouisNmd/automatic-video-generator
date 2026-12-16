import { STEP_LABELS, formatUsd } from "../../format";
import type { RunCtx } from "./useRun";

/** Cost, duration, voice engine and the problems of the run, always shown under the stage frame. */
export function SummaryCard({ r }: { r: RunCtx }) {
  const { detail } = r;
  const [low, high] = detail.target_duration ?? [];
  const duration = detail.duration ?? null;
  const outOfTarget = duration !== null && low !== undefined && (duration < low || duration > high);
  return (
    <section className="card summary">
      <p>
        Coût : <strong>{detail.cost_usd !== null && detail.cost_usd !== undefined ? formatUsd(detail.cost_usd) : "aucun appel enregistré"}</strong>
        {" · "}Durée : <strong className={outOfTarget ? "error" : ""}>{duration !== null ? `${duration.toFixed(1)} s` : "–"}</strong>
        {low !== undefined ? <span className="muted"> (cible {low}-{high} s)</span> : null}
        {detail.voice_engine ? (
          <>
            {" · "}Voix :{" "}
            {detail.voice_engine === "elevenlabs" ? (
              "ElevenLabs"
            ) : (
              <strong className="warn">voix de secours {detail.voice_engine} (ElevenLabs n'a pas été utilisé)</strong>
            )}
          </>
        ) : null}
        {detail.locked ? <span className="pill pill-busy">tâche en cours</span> : null}
      </p>
      <ul className="step-details">
        {Object.entries(detail.steps ?? {})
          .filter(([, s]) => s.detail || s.error)
          .map(([name, s]) => (
            <li key={name} className={s.error ? "error" : "muted"}>
              {STEP_LABELS[name] ?? name} : {s.error ?? s.detail}
            </li>
          ))}
      </ul>
      {(detail.missing ?? []).length ? <p className="small muted">À venir : {(detail.missing ?? []).join(" · ")}</p> : null}
      {(detail.problems ?? []).map((p) => (
        <p key={p} className="small error">
          {p}
        </p>
      ))}
    </section>
  );
}
