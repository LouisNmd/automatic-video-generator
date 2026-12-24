import type { StepSummary } from "../../api/client";
import { STATUS_LABELS, STEP_LABELS, STEP_ORDER } from "../../format";

/** One badge per pipeline step, coloured by status; the error is in the tooltip and read aloud. */
export function StepBadges({ steps }: { steps: Record<string, StepSummary> }) {
  return (
    <ul className="steps" aria-label="Étapes">
      {STEP_ORDER.filter((name) => steps[name]).map((name) => {
        const step = steps[name];
        const status = step.status ?? "pending";
        const extra = step.error ? ` — ${step.error}` : step.detail ? ` — ${step.detail}` : "";
        const text = `${STEP_LABELS[name]} : ${STATUS_LABELS[status] ?? status}${extra}`;
        return (
          <li key={name} className={`step step-${status}`} title={text} aria-label={text}>
            {STEP_LABELS[name]}
          </li>
        );
      })}
    </ul>
  );
}
