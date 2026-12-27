import { LogView } from "./LogView";
import { useEffect, useMemo, useState } from "react";
import { type JobEvent, type JobView } from "../api/client";
import { STEP_LABELS } from "../format";
import { Elapsed } from "./Loading";
import { Button, LinkButton } from "../ui/Button";
import { Disclosure } from "../ui/Disclosure";
import { Badge } from "../ui/Badge";
import { getJob, jobEventsUrl, stopJob } from "../api/jobs";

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
  /** Stable identifier of the phase the step is in (``writing``, ``review``…), when the engine gives one. */
  phase?: string;
  /** Part of the whole task done, 0 to 1, when the engine says it (#526): the bar comes from it alone. */
  fraction?: number;
  /** A real count read from the engine's own words (« dessin 4 / 13 »): the only thing a bar is drawn from. */
  count?: { done: number; total: number };
  publish: Record<string, { status: string; url?: string; error?: string }>;
  /** The report of a drawing task (#216): counts and the scenes to take up again (displayed numbers). */
  layers?: LayersReport;
}

export interface LayersReport {
  drawn: number;
  reused: number;
  refused_scenes: number[];
  failed_scenes: number[];
  skipped: number;
  skipped_scenes: number[];
  tripped: boolean;
}

const plural = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;

/** The sentence after a drawing task, from its report (never from the error text). */
export function layersSentence(r: LayersReport): string {
  const lost = [...new Set([...r.refused_scenes, ...r.failed_scenes])].sort((a, b) => a - b);
  const parts = [plural(r.drawn, "dessin fait", "dessins faits")];
  if (lost.length) parts.push(`${lost.length} scène${lost.length > 1 ? "s" : ""} avec un dessin refusé (scènes ${lost.join(", ")})`);
  let text = parts.join(", ");
  if (r.tripped) text += ` — arrêt anticipé après 4 refus${r.skipped ? `, ${plural(r.skipped, "dessin non lancé", "dessins non lancés")}` : ""}`;
  return text;
}

/** What the events of a task say so far: state of each step, of each scene, and the log. */
export function summarise(events: JobEvent[]): JobSummary {
  const steps = new Map<string, { step: string; status: string; detail?: string; error?: string }>();
  const scenes: Record<string, Record<string, string>> = {};
  const logs: { level: string; message: string }[] = [];
  let progress: string | undefined;
  let phase: string | undefined;
  let count: { done: number; total: number } | undefined;
  let fraction: number | undefined;
  let layers: LayersReport | undefined;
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
      phase = typeof e.phase === "string" ? e.phase : undefined;
      fraction = typeof e.fraction === "number" ? Math.min(1, Math.max(0, e.fraction)) : undefined;
      // With a fraction, the « k sur N » of the sentence is the count of one step only: it must not draw a bar.
      const found = fraction === undefined ? /(\d+)\s*(?:\/|sur)\s*(\d+)/.exec(progress) : null;
      count = found && Number(found[2]) > 0 ? { done: Number(found[1]), total: Number(found[2]) } : undefined;
    } else if (e.type === "layers_report") {
      layers = {
        drawn: Number(e.drawn ?? 0),
        reused: Number(e.reused ?? 0),
        refused_scenes: (e.refused_scenes as number[] | undefined) ?? [],
        failed_scenes: (e.failed_scenes as number[] | undefined) ?? [],
        skipped: Number(e.skipped ?? 0),
        skipped_scenes: (e.skipped_scenes as number[] | undefined) ?? [],
        tripped: e.tripped === true,
      };
    }
  }
  return { steps: [...steps.values()], scenes, logs, progress, phase, count, fraction, publish, layers };
}

/** What a running task lets the stages show where their result will arrive (#229). */
export interface JobInfo {
  running: boolean;
  startedAt: string | null;
  /** Steps that have started and not ended. */
  active: string[];
  phase: string | undefined;
  /** The last « k sur N » the engine said, when it said one (#272). */
  count?: { done: number; total: number };
  /** Scenes (or cast ids) of each step and their status, from the events. */
  scenes: Record<string, Record<string, string>>;
}

interface Props {
  jobId: string;
  /** What the task is doing, for the stages (called when it changes). */
  onInfo?: (info: JobInfo | null) => void;
  /** Called once when the task ends (the page reloads the run). */
  onEnd?: (job: JobView) => void;
  /** Proposed actions after an error (fact-check blocked…). */
  onResume?: (acceptFactcheck: boolean) => unknown;
  /** Opens a scene (0-based index): the scenes to take up again in a drawing report are clickable. */
  onOpenScene?: (index: number) => void;
}

/** Live progress of one task, its log, its error with the next step, and the stop button. */
export function JobPanel({ jobId, onEnd, onResume, onOpenScene, onInfo }: Props) {
  const [job, setJob] = useState<JobView | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [showLog, setShowLog] = useState(false);
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    let closed = false;
    let cleanup = () => {};
    getJob(jobId).then((j) => {
      if (closed) return;
      setJob(j);
      setEvents(j.events ?? []);
      if (j.status !== "running") {
        onEnd?.(j);
        return;
      }
      if (typeof EventSource === "undefined") return;
      const source = new EventSource(jobEventsUrl(jobId, (j.events ?? []).length));
      source.onmessage = (m) => setEvents((list) => [...list, JSON.parse(m.data) as JobEvent]);
      source.addEventListener("end", () => {
        source.close();
        getJob(jobId).then((done) => {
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
  const running = job?.status === "running";
  const startedAt = job?.started_at ?? null;
  const activeKey = summary.steps
    .filter((s) => s.status === "started")
    .map((s) => s.step)
    .join(",");
  useEffect(() => {
    if (!onInfo) return;
    onInfo(
      job
        ? { running, startedAt, active: activeKey ? activeKey.split(",") : [], phase: summary.phase, count: summary.count, scenes: summary.scenes }
        : null,
    );
    // onInfo is a state setter of the page: following it would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, startedAt, activeKey, summary.phase, summary.scenes, !job]);
  if (!job) return null;
  const clipsRunning = summary.steps.some((s) => s.step === "clips" && s.status === "started");
  // « Tout faire d'une traite » is taken up again from the header, with its own quote (#528): no retry here.
  const chain = job.command?.[0] === "auto" || job.command?.includes("--auto");

  const stop = async () => {
    setStopping(true);
    try {
      setJob(await stopJob(jobId));
    } finally {
      setStopping(false);
    }
  };

  return (
    <section className={`card job job-${job.status}`} aria-label={`Tâche ${job.label}`} role="status">
      <div className="job-line">
        <strong>{job.label}</strong>{" "}
        <Badge>{{ running: "en cours", done: "terminée", failed: "en échec", stopped: "arrêtée" }[job.status]}</Badge>
        {running && summary.progress ? <span className="small"> {summary.progress}</span> : null}
        {running && summary.count ? (
          <span className="small">
            {" "}
            · {summary.count.done} sur {summary.count.total}
          </span>
        ) : null}
        {running && summary.fraction !== undefined ? <span className="small"> · {Math.floor(summary.fraction * 100)} %</span> : null}
        {running ? (
          <>
            {" "}
            <Elapsed startedAt={job.started_at} active={running} />
          </>
        ) : null}
        {running ? (
          <Button variant="danger" onClick={stop} disabled={stopping}>
            {clipsRunning ? "Arrêter le suivi" : "Arrêter"}
          </Button>
        ) : null}
      </div>
      {running && summary.count ? (
        <div
          className="job-bar"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={summary.count.total}
          aria-valuenow={Math.min(summary.count.done, summary.count.total)}
          aria-label={`${summary.count.done} sur ${summary.count.total}`}
        >
          <span style={{ transform: `scaleX(${Math.min(1, summary.count.done / summary.count.total)})`, width: "100%" }} />
        </div>
      ) : null}
      {running && summary.fraction !== undefined ? (
        <div
          className="job-bar"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.floor(summary.fraction * 100)}
          aria-label={summary.progress}
        >
          <span style={{ transform: `scaleX(${summary.fraction})`, width: "100%" }} />
        </div>
      ) : null}
      {running && clipsRunning ? (
        <p className="small muted">
          Les clips déjà demandés continuent chez le fournisseur : ils seront repris sans être payés deux fois à la
          prochaine animation.
        </p>
      ) : null}
      <Disclosure className="job-details" title="Détail de la tâche" summaryProps={{ "className": "small" }}>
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
        <LinkButton className="small" onClick={() => setShowLog((v) => !v)}>
          {showLog ? "Masquer le journal" : `Journal (${summary.logs.length} lignes)`}
        </LinkButton>
        {showLog ? <LogView lines={summary.logs} stderr={job.stderr} /> : null}
      </Disclosure>
      {summary.layers && !running ? (
        <div className="layers-report">
          <p>{layersSentence(summary.layers)}</p>
          {(() => {
            const lost = [
              ...new Set([...summary.layers.refused_scenes, ...summary.layers.failed_scenes, ...summary.layers.skipped_scenes]),
            ].sort((a, b) => a - b);
            return lost.length && onOpenScene ? (
              <p className="small">
                À reprendre :{" "}
                {lost.map((n) => (
                  <LinkButton key={n} className="small" onClick={() => onOpenScene(n - 1)}>
                    Scène {n}
                  </LinkButton>
                ))}
              </p>
            ) : null;
          })()}
        </div>
      ) : null}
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
              <Button onClick={() => onResume(false)}>
                J'ai corrigé, reprendre
              </Button>
              <Button onClick={() => onResume(true)}>Maintenir le texte</Button>
            </div>
          ) : job.error.kind === "RunLockedError" || job.error.kind === "RunBusyError" ? (
            <p className="small muted">Une tâche est déjà en cours sur cette vidéo : attendez sa fin.</p>
          ) : onResume && !chain ? (
            <div className="actions">
              <Button onClick={() => onResume(false)}>Réessayer</Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
