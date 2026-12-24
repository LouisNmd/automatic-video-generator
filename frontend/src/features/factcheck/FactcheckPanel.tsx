import { useLiveCheck } from "../../shared/Editors";
import { VoiceImpactNotice } from "../../shared/VoiceImpactNotice";
import { useState } from "react";
import { api, json, type FactcheckFixed, type RunDetail } from "../../api/client";
import { formatUsd } from "../../format";
import { useUnsaved } from "../../shared/drafts";
import { hookWords, spokenWords } from "../../shared/Editors";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";
import { Badge } from "../../ui/Badge";

interface Props {
  run: string;
  detail: RunDetail;
  /** Another task is running on this run: nothing can be edited. */
  busy: boolean;
  /** Asked before saving (the page warns when stages after the check are validated); false cancels. */
  beforeSave: () => Promise<boolean>;
  /** After a save: the page reloads the run and shows the warnings. */
  saved: (result: FactcheckFixed) => void;
  /** Starts the check of the modified scenes (paid: the page asks for the confirmation). */
  recheck: () => void;
}

/** One contested scene: its text and claims, corrected in place, without leaving the Vérification stage. */
function SceneFix({
  run,
  index,
  detail,
  proposals,
  beforeSave,
  saved,
  onClose,
}: {
  run: string;
  index: number;
  detail: RunDetail;
  proposals: { claim: string; correction: string }[];
  beforeSave: () => Promise<boolean>;
  saved: (result: FactcheckFixed) => void;
  onClose: () => void;
}) {
  const scene = (detail.scenes ?? []).find((s) => s.index === index);
  const [text, setText] = useState(scene?.text ?? "");
  const [claims, setClaims] = useState<string[]>(
    (scene?.claims ?? []).length ? [...(scene?.claims ?? [])] : [scene?.text ?? ""],
  );
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const limit = index === 0 ? detail.max_hook_words : detail.max_scene_words;
  const words = (index === 0 ? hookWords : spokenWords)(text).length;
  const [agreed, setAgreed] = useState(false);
  const changed = text !== (scene?.text ?? "");
  const check = useLiveCheck(run, changed ? { scenes: [{ index, text }], cast: [] } : null);

  const save = async () => {
    setError(null);
    if (!(await beforeSave())) return false;
    setWorking(true);
    try {
      const result = await api<FactcheckFixed>(
        `/api/runs/${encodeURIComponent(run)}/scenes/${index}/factcheck-fix`,
        json("PUT", {
          text,
          claims: claims.map((c) => c.trim()).filter(Boolean),
          ...(agreed && check?.voice?.silent ? { silent_voice: true } : {}),
        }),
      );
      saved(result);
      onClose();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setWorking(false);
    }
  };
  const initialClaims = (scene?.claims ?? []).length ? (scene?.claims ?? []) : [scene?.text ?? ""];
  const dirty = text !== (scene?.text ?? "") || JSON.stringify(claims) !== JSON.stringify(initialClaims);
  useUnsaved(`factcheck:${index}`, dirty, save, onClose);

  return (
    <div className="fix-editor">
      <Field label="Texte dit à voix haute">
        <TextArea aria-label={`Texte de la scène ${index + 1}`} value={text} onChange={(e) => setText(e.target.value)} />
      </Field>
      <p className={`small ${limit && words > limit ? "warn" : "muted"}`}>
        {words} mot{words > 1 ? "s" : ""}
        {limit ? ` (${limit} au plus)` : ""}
      </p>
      <p className="small">Affirmations à vérifier (5 au plus) :</p>
      {claims.map((claim, i) => (
        <div key={i} className="fix-claim">
          <TextInput
            aria-label={`Affirmation ${i + 1} de la scène ${index + 1}`}
            value={claim}
            onChange={(e) => setClaims(claims.map((c, j) => (j === i ? e.target.value : c)))}
          />
          <Button aria-label={`Retirer l'affirmation ${i + 1}`} onClick={() => setClaims(claims.filter((_, j) => j !== i))}>
            Retirer
          </Button>
        </div>
      ))}
      <div className="row">
        <Button disabled={claims.length >= 5} onClick={() => setClaims([...claims, ""])}>
          Ajouter une affirmation
        </Button>
        {proposals.map(({ claim, correction }) => (
          <Button
            key={claim}
            aria-label={`Reprendre la correction : ${claim}`}
            onClick={() => setClaims([...claims.filter((c) => c.trim()), correction])}
          >
            Reprendre la correction
          </Button>
        ))}
      </div>
      <VoiceImpactNotice impact={changed ? (check?.voice ?? null) : null} agreed={agreed} onChange={setAgreed} />
      {error ? <p className="error small">{error}</p> : null}
      <div className="row">
        <Button variant="primary" disabled={working || !text.trim()} onClick={() => save()}>
          Enregistrer
        </Button>
        <Button disabled={working} onClick={onClose}>
          Annuler
        </Button>
      </div>
    </div>
  );
}

/** The fact-check of a run, grouped by scene, with the small editor of the contested scenes. */
export function FactcheckPanel({ run, detail, busy, beforeSave, saved, recheck }: Props) {
  const fc = detail.factcheck;
  const [open, setOpen] = useState<number | null>(null);
  if (!fc) return null;
  const editable = new Set(fc.editable_scenes ?? []);
  const changed = new Set(fc.changed_scenes ?? []);
  const scenes = [...new Set(fc.checks.map((c) => c.scene))].sort((a, b) => a - b);

  return (
    <>
      {changed.size ? (
        <p>
          <Button disabled={busy} onClick={recheck}>
            Revérifier les scènes modifiées ({changed.size})
            {fc.recheck_usd ? ` · ~${formatUsd(fc.recheck_usd)}` : ""}
          </Button>
        </p>
      ) : null}
      {scenes.map((scene) => {
        const checks = fc.checks.filter((c) => c.scene === scene);
        return (
          <div key={scene} className="claim-scene">
            <h4>
              Scène {scene + 1}{" "}
              {changed.has(scene) ? <Badge tone="attention">modifiée, à revérifier</Badge> : null}
            </h4>
            {editable.has(scene) && open !== scene ? (
              <p className="small">
                {(detail.scenes ?? []).find((s) => s.index === scene)?.text}{" "}
                <Button disabled={busy} onClick={() => setOpen(scene)}>
                  Corriger cette scène
                </Button>
              </p>
            ) : null}
            {open === scene ? (
              <SceneFix
                run={run}
                index={scene}
                detail={detail}
                proposals={checks
                  .filter((c) => c.verdict !== "confirmed" && c.correction)
                  .map((c) => ({ claim: c.claim, correction: c.correction ?? "" }))}
                beforeSave={beforeSave}
                saved={saved}
                onClose={() => setOpen(null)}
              />
            ) : null}
            <ul className="claims">
              {checks.map((c, i) => (
                <li key={i} className={`claim claim-${c.verdict}`}>
                  <Badge>{c.verdict_label}</Badge> {c.claim}
                  <div className="small">{c.explanation}</div>
                  {c.correction ? <div className="small">Correction proposée : {c.correction}</div> : null}
                  {(c.sources ?? []).map((s) => (
                    <div key={s.url} className="small">
                      <a href={s.url} target="_blank" rel="noreferrer">
                        {s.title}
                      </a>
                    </div>
                  ))}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </>
  );
}
