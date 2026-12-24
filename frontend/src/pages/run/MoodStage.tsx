import { useEffect, useState } from "react";
import { api, json, type Plan, type ScriptPatch, type ScriptSaved } from "../../api/client";
import { useUnsaved } from "../../components/drafts";
import { ShotsPanel } from "../../components/ShotsPanel";
import { PALETTE_LABELS } from "../../components/Editors";
import { Field } from "../../ui/Field";
import { formatUsd } from "../../format";
import type { RunCtx } from "./useRun";
import { Button } from "../../ui/Button";
import { Select, TextInput } from "../../ui/inputs";
import { Panel } from "../../ui/Panel";

/** « Ambiance » (stage `mood`, #407): time, place and palette, settled before any drawing is paid. */
export function MoodStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (r.current !== "mood") return null;
  const setting = detail.setting ?? "";
  const palette = detail.palette || "warm";
  return (
    <Panel title="Ambiance" level={3}>
      <p className="small muted">Pour toutes les images de la vidéo, des personnages aux scènes.</p>
      {/* Remounted when the saved values change: the fields show what the script now holds. */}
      <MoodEditor key={`${setting}|${palette}`} r={r} setting={setting} palette={palette} />
      <ShotsPanel
        run={detail.id}
        refresh={detail}
        disabled={r.busy}
        working={r.working("shots")}
        onJob={(job) => r.followJob(job)}
        onSaved={() => r.load()}
      />
    </Panel>
  );
}

function MoodEditor({ r, setting, palette }: { r: RunCtx; setting: string; palette: string }) {
  const [place, setPlace] = useState(setting);
  const [tone, setTone] = useState(palette);
  const [answer, setAnswer] = useState<{ key: string; plan: Plan } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const base = `/api/runs/${encodeURIComponent(r.detail.id)}`;
  const dirty = place.trim() !== setting || tone !== palette;
  const patch: ScriptPatch = { setting: place, palette: tone, scenes: [], cast: [] };
  const key = JSON.stringify(patch);

  // What saving would have drawn again, and its cost: the engine's cache rules say it, before anything is saved.
  useEffect(() => {
    if (!dirty) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api<Plan>(`${base}/script/redraw-plan`, json("POST", patch)).then(
        (plan) => current && setAnswer({ key, plan }),
        () => undefined,
      );
    }, 400);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, key, dirty]);

  const reset = () => {
    setPlace(setting);
    setTone(palette);
  };
  const save = async () => {
    if (!(await r.guardEdit("mood")())) return false;
    setError(null);
    try {
      r.onSaved(await api<ScriptSaved>(`${base}/script`, json("PUT", patch)));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  useUnsaved("mood", dirty, save, reset);
  const plan = dirty && answer?.key === key ? answer.plan : null; // an answer about other values is ignored
  const items = plan?.items ?? [];

  return (
    <div className="editor">
      <Field label="Époque et lieu" hint="En anglais">
        <TextInput value={place} onChange={(e) => setPlace(e.target.value)} />
      </Field>
      <Field label="Palette">
        <Select value={tone} onChange={(e) => setTone(e.target.value)}>
          {Object.entries(PALETTE_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      {items.length ? (
        <p className="small warn">
          Après enregistrement, à redessiner : {items.map((i) => i.label).join(" ; ")} (≈ {formatUsd(plan?.usd_high)}). Les
          clips de ces scènes seront aussi à refaire.
        </p>
      ) : null}
      {error ? <p className="error small">{error}</p> : null}
      {dirty ? (
        <div className="actions">
          <Button variant="primary" disabled={r.busy} onClick={() => save()}>
            Enregistrer
          </Button>
          <Button onClick={reset}>Annuler</Button>
        </div>
      ) : null}
    </div>
  );
}
