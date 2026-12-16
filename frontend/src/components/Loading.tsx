import { useEffect, useState } from "react";

/** « 1 min 05 s » from a number of seconds (never a percentage: only what the engine knows, or the time elapsed). */
export function formatElapsed(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

/** Seconds since ``startedAt`` (an ISO date from the server), ticking each second; ``null`` without a start. */
export function useElapsed(startedAt: string | null | undefined, active: boolean): number | null {
  const start = startedAt ? new Date(startedAt).getTime() : NaN;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active || Number.isNaN(start)) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, start]);
  if (Number.isNaN(start)) return null;
  return Math.max(0, (now - start) / 1000);
}

/**
 * The time elapsed, for the eye only: it is hidden from screen readers so that a second is never announced (#229).
 * Nothing is shown when the start is unknown.
 */
export function Elapsed({ startedAt, active }: { startedAt: string | null | undefined; active: boolean }) {
  const seconds = useElapsed(startedAt, active);
  if (seconds === null) return null;
  return (
    <span className="elapsed small muted" aria-hidden="true">
      {formatElapsed(seconds)}
    </span>
  );
}

/** Grey lines where text will arrive (decoration: hidden from screen readers). */
export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="skeleton" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="skeleton-line" style={{ width: `${92 - ((i * 17) % 40)}%` }} />
      ))}
    </div>
  );
}

/** A 9:16 frame where an image will arrive, with a pencil that draws (only this one frame is animated). */
export function ImageLoading({ label }: { label?: string }) {
  return (
    <div className="image-loading" aria-hidden="true">
      <svg viewBox="0 0 90 160" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">
        <rect x="6" y="6" width="78" height="148" rx="6" className="image-loading-frame" />
        <path d="M22 110 C 34 70, 56 120, 68 56" className="image-loading-stroke" />
        <g className="image-loading-pencil">
          <path d="M60 36 l8 8 -22 22 -10 2 2 -10 z" />
        </g>
      </svg>
      {label ? <span className="small muted">{label}</span> : null}
    </div>
  );
}

/** Moving bars while a voice is being made. */
export function WaveLoading() {
  return (
    <div className="wave-loading" aria-hidden="true">
      {Array.from({ length: 12 }, (_, i) => (
        <span key={i} style={{ animationDelay: `${i * 90}ms` }} />
      ))}
    </div>
  );
}

export interface Phase {
  id: string;
  label: string;
}

/** The phases a step goes through, the current one marked in words (a phase unknown to the list marks none). */
export function PhaseList({ phases, current }: { phases: Phase[]; current: string | undefined }) {
  const at = phases.findIndex((p) => p.id === current);
  return (
    <ol className="phase-list small">
      {phases.map((p, i) => (
        <li key={p.id} className={i === at ? "phase-current" : i < at ? "phase-done" : "phase-todo"}>
          <span aria-hidden="true">{i < at ? "✓ " : i === at ? "▸ " : "· "}</span>
          {p.label}
          {i === at ? " (en cours)" : i < at ? " (fait)" : ""}
        </li>
      ))}
    </ol>
  );
}
