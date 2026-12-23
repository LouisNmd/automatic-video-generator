import type { components } from "../api/schema";
import { Checkbox } from "../ui/inputs";

type Impact = components["schemas"]["VoiceImpact"];

/** What saving does to the paid voice, with the box that keeps it (#302). Unticked unless the person ticks it. */
export function VoiceImpactNotice({ impact, agreed, onChange }: { impact: Impact | null; agreed: boolean; onChange: (agreed: boolean) => void }) {
  if (!impact) return null;
  return (
    <div className="small">
      <p className={impact.silent ? "muted" : "warn"}>{impact.message}</p>
      {impact.silent ? (
        <label className="check">
          <Checkbox checked={agreed} onChange={(e) => onChange(e.target.checked)} />
          Cette correction ne change pas la prononciation
        </label>
      ) : null}
    </div>
  );
}
