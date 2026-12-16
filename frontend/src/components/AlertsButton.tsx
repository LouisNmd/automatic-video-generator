import { useEffect, useRef, useState } from "react";
import { sceneNumber } from "../format";
import type { RunDetail } from "../api/client";

export type Alert = NonNullable<RunDetail["quality"]>[number];

/** Delay before a hover opens the list, and before leaving it closes it (WCAG 1.4.13: the pointer may enter it). */
const OPEN_DELAY = 200;
const CLOSE_DELAY = 300;

/**
 * The alerts of the run in the header (#228): one button with the count, the list opens on hover, a click keeps it open
 * (Enter does the same), a second click, the cross or Escape closes it. The server gives the list; this only shows it.
 * « Bloquant » items are not here: the page writes them in its own header and in their stage, never in a hover only.
 */
export function AlertsButton({
  alerts,
  blocking,
  stageLabel,
  onOpen,
}: {
  alerts: Alert[];
  blocking: number;
  stageLabel: (stage: string) => string;
  onOpen: (alert: Alert) => void;
}) {
  const [hover, setHover] = useState(false);
  const [pinned, setPinned] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const open = hover || pinned;
  const wrapper = useRef<HTMLDivElement>(null);

  const later = (value: boolean, delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setHover(value), delay);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        window.clearTimeout(timer.current);
        setHover(false);
        setPinned(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (alerts.length === 0 && blocking === 0) return null;
  const label = alerts.length ? `${alerts.length} à regarder` : "Rien d'autre à regarder";
  return (
    <div
      className="alerts"
      ref={wrapper}
      onMouseEnter={() => later(true, OPEN_DELAY)}
      onMouseLeave={() => later(false, CLOSE_DELAY)}
    >
      <button
        type="button"
        className="alerts-button"
        aria-expanded={open}
        aria-controls="alerts-list"
        aria-haspopup="true"
        onClick={() => {
          window.clearTimeout(timer.current);
          setHover(false);
          setPinned((p) => !p);
        }}
      >
        <span aria-hidden="true">⚠ </span>
        {label}
        {blocking ? ` · ${blocking} à corriger` : ""}
      </button>
      {open ? (
        <div className="run-pop alerts-pop" id="alerts-list" role="region" aria-label="Points à regarder">
          <button
            type="button"
            className="link small alerts-close"
            aria-label="Fermer la liste"
            onClick={() => {
              window.clearTimeout(timer.current);
              setHover(false);
              setPinned(false);
            }}
          >
            ✕
          </button>
          {alerts.length === 0 ? (
            <p className="small muted">Rien à regarder.</p>
          ) : (
            <ul className="small">
              {alerts.map((alert, index) => (
                <li key={`${alert.rule}-${index}-${alert.message}`}>
                  <strong>
                    {alert.scene != null ? `Scène ${sceneNumber(alert.scene)} · ` : ""}
                    {stageLabel(alert.stage)}
                  </strong>{" "}
                  — {alert.message}{" "}
                  <button type="button" className="link small" onClick={() => onOpen(alert)}>
                    Voir
                  </button>
                  {alert.rule && alert.url ? (
                    <>
                      {" "}
                      <a href={alert.url} target="_blank" rel="noreferrer" aria-label={`Pourquoi ? Source de la règle ${alert.rule}`}>
                        Pourquoi ?
                      </a>
                    </>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}
