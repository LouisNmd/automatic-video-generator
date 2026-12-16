import { useState } from "react";
import { AssemblyEffects } from "../../components/AssemblyEffects";
import { formatUsd } from "../../format";
import { ReadingWarnings } from "./ReadingWarnings";
import type { RunCtx } from "./useRun";

/** Checklist ticks are kept in the interface only (this browser), never in the run. */
function useChecklist(run: string) {
  const key = `checklist:${run}`;
  const [ticked, setTicked] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(window.localStorage.getItem(key) ?? "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });
  const toggle = (id: string) =>
    setTicked((current) => {
      const next = { ...current, [id]: !current[id] };
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* storage unavailable: kept in memory */
      }
      return next;
    });
  return [ticked, toggle] as const;
}

/** « Assemblage » (stage `assemble`): the sound and flash choices, the assembly button and the checklist. */
export function AssembleStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  const [ticked, toggle] = useChecklist(r.id);
  if (!r.shows("assemble")) return null;
  return (
    <section className="card">
      <ReadingWarnings lines={detail.reading_warnings ?? []} />
      {/* Mounted only here: it reads its data again every time the stage is shown. */}
      <AssemblyEffects run={detail.id} scenes={detail.scenes ?? []} disabled={r.busy} notMade={!detail.final} />
      {r.current === "assemble" && r.canRun ? (
        <div className="actions">
          <button className="primary" disabled={r.busy} onClick={() => void r.runStage("assemble")}>
            {r.currentState?.status === "ready" ? "Assembler la vidéo" : "Réassembler"}
          </button>
        </div>
      ) : null}
      <h3>Liste de validation</h3>
      <ul className="checklist">
        {(detail.checklist ?? []).map((item) => (
          <li key={item.id}>
            <label>
              <input type="checkbox" checked={!!ticked[item.id]} onChange={() => toggle(item.id)} /> {item.label}
              {item.detail ? <span className="muted"> — {item.detail}</span> : null}
            </label>
          </li>
        ))}
      </ul>
      {detail.clips_estimate ? (
        <p className="small muted">
          Animation des {detail.clips_estimate.scenes} images clés ({detail.clips_estimate.model} via {detail.clips_estimate.provider}) :{" "}
          {detail.clips_estimate.seconds} s, ~{formatUsd(detail.clips_estimate.dollars)}
        </p>
      ) : null}
    </section>
  );
}
