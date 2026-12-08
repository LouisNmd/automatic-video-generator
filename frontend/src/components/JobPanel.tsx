import { useEffect, useMemo, useState } from "react";
import { api, type JobEvent, type JobView } from "../api/client";
import { STEP_LABELS } from "../format";

const SCENE_STATUS: Record<string, string> = {
  started: "en cours",
  done: "fait",
  reused: "inchangé",
  failed: "échec",
  created: "tâche créée",
  pending: "chez le fournisseur",
  resumed: "repris",
};

export interface JobSummary {
  steps: { step: string; status: string; detail?: string; error?: string }[];
  scenes: Record<string, Record<string, string>>;
  logs: { level: string; message: string }[];
  progress?: string;
  publish: Record<string, { status: string; url?: string; error?: string }>;
}

/** What the events of a task say so far: state of each step, of each scene, and the log. */
export function summarise(events: JobEvent[]): JobSummary {
  const steps = new Map<string, { step: string; status: string; detail?: string; error?: string }>();
  const scenes: Record<string, Record<string, string>> = {};
  const logs: { level: string; message: string }[] = [];
  let progress: string | undefined;
  const publish: JobSummary["publish"] = {};
  for (const e of events) {
    if (e.type === "publish") {
      publish[String(e.platform)] = { status: String(e.status), url: e.url as string | undefined, error: e.error as string | undefined };
    }
    if (e.type === "step") {
      steps.set(String(e.step), {
        step: String(e.step),
        status: String(e.status),
        detail: e.detail as string | undefined,
        error: e.error as string | undefined,
      });
    } else if (e.type === "scene") {
      const step = String(e.step);
      scenes[step] = { ...(scenes[step] ?? {}), [String(e.scene)]: String(e.status) };
    } else if (e.type === "log") {
      logs.push({ level: String(e.level), message: String(e.message) });
    } else if (e.type === "progress") {
      progress = String(e.detail);
    }
  }
  return { steps: [...steps.values()], scenes, logs, progress, publish };
}

interface Props {
  jobId: string;
  /** Called once when the task ends (the page reloads the run). */
  onEnd?: (job: JobView) => void;
  /** Proposed actions after an error (fact-check blocked…). */
  onResume?: (acceptFactcheck: boolean) => void;
}

/** Live progress of one task, its log, its error with the next step, and the stop button. */
export function JobPanel({ jobId, onEnd, onResume }: Props) {
  const [job, setJob] = useState<JobView | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [showLog, setShowLog] = useState(false);
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    let closed = false;
    let cleanup = () => {};
    api<JobView>(`/api/jobs/${jobId}`).then((j) => {
      if (closed) return;
      setJob(j);
      setEvents(j.events ?? []);
      if (j.status !== "running") {
        onEnd?.(j);
        return;
      }
      if (typeof EventSource === "undefined") return;
      const source = new EventSource(`/api/jobs/${jobId}/events?start=${(j.events ?? []).length}`);
      source.onmessage = (m) => setEvents((list) => [...list, JSON.parse(m.data) as JobEvent]);
      source.addEventListener("end", () => {
        source.close();
        api<JobView>(`/api/jobs/${jobId}`).then((done) => {
          setJob(done);
          setEvents(done.events ?? []);
          onEnd?.(done);
        });
      });
      cleanup = () => source.close();
    });
    return () => {
      closed = true;
      cleanup();
    };
    // onEnd is a callback from the page: following it would reconnect on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  const summary = useMemo(() => summarise(events), [events]);
  if (!job) return null;
  const running = job.status === "running";
  const clipsRunning = summary.steps.some((s) => s.step === "clips" && s.status === "started");

  const stop = async () => {
    setStopping(true);
    try {
      setJob(await api<JobView>(`/api/jobs/${jobId}/stop`, { method: "POST" }));
    } finally {
      setStopping(false);
    }
  };

  return (
    <section className={`card job job-${job.status}`} aria-label={`Tâche ${job.label}`}>
      <header className="page-header">
        <h3>
          {job.label}{" "}
          <span className="pill">
            {{ running: "en cours", done: "terminée", failed: "en échec", stopped: "arrêtée" }[job.status]}
          </span>
        </h3>
        {running ? (
          <button className="danger" onClick={stop} disabled={stopping}>
            {clipsRunning ? "Arrêter le suivi" : "Arrêter"}
          </button>
        ) : null}
      </header>
      {running && clipsRunning ? (
        <p className="small muted">
          Les clips déjà demandés continuent chez le fournisseur : ils seront repris sans être payés deux fois à la
          prochaine animation.
        </p>
      ) : null}
      {summary.progress && running ? <p className="small">{summary.progress}</p> : null}
      <ol className="job-steps">
        {summary.steps.map((s) => (
          <li key={s.step} className={`jstep jstep-${s.status === "started" ? "running" : s.status}`}>
            {STEP_LABELS[s.step] ?? s.step} : {s.status === "started" ? "en cours…" : s.status === "done" ? "fait" : "échec"}
            {s.detail ? <span className="muted"> — {s.detail}</span> : null}
            {s.error ? <span className="error"> — {s.error}</span> : null}
            {summary.scenes[s.step] ? (
              <span className="scene-dots">
                {Object.entries(summary.scenes[s.step]).map(([scene, status]) => (
                  <span key={scene} className={`dot dot-${status}`} title={`${scene} : ${SCENE_STATUS[status] ?? status}`}>
                    {scene}
                  </span>
                ))}
              </span>
            ) : null}
          </li>
        ))}
      </ol>
      {Object.keys(summary.publish).length ? (
        <ul className="platform-results">
          {Object.entries(summary.publish).map(([platform, r]) => (
            <li key={platform} className={r.status === "failed" ? "error" : ""}>
              {platform} :{" "}
              {r.status === "done" ? (r.url ? <a href={r.url} target="_blank" rel="noreferrer">{r.url}</a> : "envoyée") : r.status === "failed" ? `échec — ${r.error}` : "envoi…"}
            </li>
          ))}
        </ul>
      ) : null}
      {job.error ? (
        <div className="job-error">
          <p className="error">{job.error.message}</p>
          {job.error.kind === "FactCheckBlocked" && onResume ? (
            <div className="actions">
              <button className="primary" onClick={() => onResume(false)}>
                J'ai corrigé, reprendre
              </button>
              <button onClick={() => onResume(true)}>Maintenir le texte</button>
            </div>
          ) : job.error.kind === "RunLockedError" || job.error.kind === "RunBusyError" ? (
            <p className="small muted">Une autre commande travaille sur ce run : attendez sa fin.</p>
          ) : onResume ? (
            <div className="actions">
              <button onClick={() => onResume(false)}>Corriger puis reprendre</button>
            </div>
          ) : null}
        </div>
      ) : null}
      <button className="link small" onClick={() => setShowLog((v) => !v)}>
        {showLog ? "Masquer le journal" : `Journal (${summary.logs.length} lignes)`}
      </button>
      {showLog ? (
        <pre className="log">
          {summary.logs.map((l) => `${l.level.padEnd(8)} ${l.message}`).join("\n")}
          {job.stderr?.length ? "\n--- sortie d'erreur ---\n" + job.stderr.join("\n") : ""}
        </pre>
      ) : null}
    </section>
  );
}
