import { useState } from "react";
import { api, json, type RunDetail, type ScriptSaved } from "../../api/client";
import { useLiveCheck } from "../../shared/Editors";
import { count } from "./ScriptReader";
import { VoiceImpactNotice } from "../../shared/VoiceImpactNotice";
import { Button } from "../../ui/Button";
import { Checkbox } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";

/** « Relecture orthographique » (#303): proposals with boxes, none ticked; saved through the usual texts route. */
export function ProofreadingPanel({
  detail,
  busy,
  onRead,
  checking,
  beforeSave,
  onSaved,
  open,
  onToggle,
}: {
  detail: RunDetail;
  busy: boolean;
  onRead: () => void;
  /** The spelling check is running. */
  checking?: boolean;
  beforeSave: () => Promise<boolean>;
  onSaved: (result: ScriptSaved) => void;
  open?: boolean;
  onToggle?: (open: boolean) => void;
}) {
  const [ticked, setTicked] = useState<number[]>([]);
  const [agreed, setAgreed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reading = detail.proofreading;
  const fixes = reading?.fixes ?? [];
  const texts = new Map((detail.scenes ?? []).map((s) => [s.index, s.text ?? ""]));
  const changed = new Map<number, string>();
  fixes.forEach((fix, i) => {
    if (ticked.includes(i)) changed.set(fix.scene, (changed.get(fix.scene) ?? texts.get(fix.scene) ?? "").replace(fix.before, () => fix.after));
  });
  const patch = changed.size ? { scenes: [...changed].map(([index, text]) => ({ index, text })), cast: [] } : null;
  const check = useLiveCheck(detail.id, patch);
  const impact = patch ? (check?.voice ?? null) : null;

  const found = !reading
    ? "pas encore faite"
    : fixes.length
      ? count(fixes.length, "proposition")
      : "aucune faute";

  const apply = async () => {
    setError(null);
    if (!patch || !(await beforeSave())) return;
    try {
      const keep = agreed && impact?.silent ? { silent_voice: true } : {};
      onSaved(await api<ScriptSaved>(`/api/runs/${encodeURIComponent(detail.id)}/script`, json("PUT", { ...patch, ...keep })));
      setTicked([]);
      setAgreed(false);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section className="proofreading" aria-label="Relecture orthographique">
      <Disclosure open={open ?? false} onToggle={(e) => onToggle?.(e.currentTarget.open)} title={<>
        Relecture orthographique · {found}
        {reading?.outdated ? " · texte modifié depuis" : ""}
      </>}>
      {reading && !fixes.length ? (
        <p className="small">{reading.outdated ? "Plus aucune proposition pour ces textes." : "Aucune faute trouvée."}</p>
      ) : null}
      {fixes.map((fix, i) => (
        <label key={`${fix.scene}-${fix.before}-${fix.after}`} className="check small">
          <Checkbox
            checked={ticked.includes(i)}
            onChange={(e) => setTicked(e.target.checked ? [...ticked, i] : ticked.filter((j) => j !== i))}
          />
          <span>
            Scène {fix.scene + 1} : <del>{fix.before}</del> → <strong>{fix.after}</strong>{" "}
            <span className="muted">
              ({fix.kind} : {fix.reason} ; {fix.silent ? "ne s'entend pas" : "s'entend : voix à refaire"})
            </span>
          </span>
        </label>
      ))}
      {patch && detail.factcheck ? (
        <p className="small warn">Modifier une scène rend son fact-check à refaire (≈ 0,01 $ par scène).</p>
      ) : null}
      <VoiceImpactNotice impact={impact} agreed={agreed} onChange={setAgreed} />
      {error ? <p className="error small">{error}</p> : null}
      <div className="actions">
        <Button busy={checking} disabled={busy} onClick={onRead}>
          Relire l'orthographe
        </Button>
        {fixes.length ? (
          <Button variant="primary" disabled={busy || !patch} onClick={() => apply()}>
            Appliquer
          </Button>
        ) : null}
      </div>
      </Disclosure>
    </section>
  );
}
