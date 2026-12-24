import { useState } from "react";
import { api, json, type RunDetail, type SceneView, type Schemas } from "../../api/client";
import { sceneNumber } from "../../format";
import { useConfirmText } from "../../shared/Confirm";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";

/** What Claude proposed for one scene: kept here until the person saves it. */
export interface PlanProposal {
  scene: number;
  shot: Schemas["Shot"];
  staging?: Schemas["Staging"] | null;
  seq: number;
}

const BEAT_LABELS: Record<string, string> = {
  hook: "accroche",
  context: "contexte",
  stakes: "enjeux",
  turn: "rebondissement",
  payoff: "chute",
};

interface Props {
  detail: RunDetail;
  busy: boolean;
  proposal: PlanProposal | null;
  onPlan: (scene: number) => void;
  onChanged: () => void;
  beforeSave: () => Promise<boolean>;
}

/** Adding, removing and moving scenes, and the shot of a new one (#300). Every action is applied at once. */
export function SceneStructure({ detail, busy, proposal, onPlan, onChanged, beforeSave }: Props) {
  const structure = detail.structure;
  const confirm = useConfirmText();
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const scenes = detail.scenes ?? [];
  if (!structure || scenes.length === 0) return null;
  const base = `/api/runs/${encodeURIComponent(detail.id)}/script/scenes`;

  const send = async (path: string, init: RequestInit) => {
    setError(null);
    if (!(await beforeSave())) return;
    try {
      const result = await api<Schemas["Restructured"]>(`${base}${path}`, init);
      setWarnings(result.warnings ?? []);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const remove = async (scene: SceneView) => {
    const number = sceneNumber(scene.index);
    if (await confirm(`Supprimer la scène ${number} ?`, "Son texte et ses affirmations seront retirés du script.", "Supprimer")) {
      await send(`/${scene.index}?confirmed=true`, { method: "DELETE" });
    }
  };

  return (
    <Disclosure className="scene-structure" title="Ajouter, retirer ou déplacer des scènes">
      {!structure.allowed ? (
        <p className="small muted">{structure.reason}</p>
      ) : (
        <>
          <p className="small muted">
            Chaque action est appliquée tout de suite. La voix, si elle existe, sera à refaire, et la vérification des
            faits à relancer pour les scènes changées.
          </p>
          <ol>
            {scenes.map((scene, i) => {
              const position = structure.scenes?.[i];
              const number = sceneNumber(scene.index);
              const beats = structure.beats?.[i] ?? [];
              return (
                <li key={`${scene.index}-${scene.text}`}>
                  <p>{scene.text || <em>Scène sans texte : écrivez-le avec « Modifier les textes ».</em>}</p>
                  <div className="actions">
                    <Button size="small" disabled={busy || !position?.up} onClick={() => send(`/${scene.index}/move`, json("POST", { direction: "up" }))} aria-label={`Monter la scène ${number}`}>
                      Monter
                    </Button>
                    <Button size="small" disabled={busy || !position?.down} onClick={() => send(`/${scene.index}/move`, json("POST", { direction: "down" }))} aria-label={`Descendre la scène ${number}`}>
                      Descendre
                    </Button>
                    <Button size="small" disabled={busy || !position || !!position.delete} title={position?.delete ?? undefined} onClick={() => remove(scene)} aria-label={`Supprimer la scène ${number}`}>
                      Supprimer
                    </Button>
                    <AddScene number={number} beats={beats} busy={busy} onAdd={(beat) => send("", json("POST", { index: i + 1, beat }))} />
                  </div>
                  {position?.delete ? <p className="small muted">{position.delete}</p> : null}
                  {!scene.shot?.frame || proposal?.scene === scene.index ? (
                    <PlanForm
                      key={proposal?.scene === scene.index ? proposal.seq : "manual"}
                      scene={scene}
                      busy={busy}
                      proposal={proposal?.scene === scene.index ? proposal : null}
                      onPlan={() => onPlan(scene.index)}
                      onSave={(shot, staging) => send(`/${scene.index}/plan`, json("PUT", { shot, staging }))}
                    />
                  ) : null}
                </li>
              );
            })}
          </ol>
        </>
      )}
      {warnings.map((warning) => (
        <p key={warning} className="warn small" role="alert">
          {warning}
        </p>
      ))}
      {error ? <p className="error small">{error}</p> : null}
    </Disclosure>
  );
}

function AddScene({ number, beats, busy, onAdd }: { number: number; beats: string[]; busy: boolean; onAdd: (beat: string) => void }) {
  const [beat, setBeat] = useState("");
  const chosen = beats.includes(beat) ? beat : (beats[0] ?? "");
  return (
    <span className="add-scene">
      <Select aria-label={`Partie du récit de la scène ajoutée après la scène ${number}`} value={chosen} onChange={(e) => setBeat(e.target.value)}>
        {beats.map((value) => (
          <option key={value} value={value}>
            {BEAT_LABELS[value] ?? value}
          </option>
        ))}
      </Select>
      <Button size="small" disabled={busy || !chosen} onClick={() => onAdd(chosen)} aria-label={`Ajouter une scène après la scène ${number}`}>
        Ajouter après
      </Button>
    </span>
  );
}

function PlanForm({
  scene,
  busy,
  proposal,
  onPlan,
  onSave,
}: {
  scene: SceneView;
  busy: boolean;
  proposal: PlanProposal | null;
  onPlan: () => void;
  onSave: (shot: Schemas["Shot"], staging: Schemas["Staging"] | null) => void;
}) {
  const [frame, setFrame] = useState(proposal?.shot.frame ?? "");
  const [motion, setMotion] = useState(proposal?.shot.motion ?? "");
  const number = sceneNumber(scene.index);
  const shot: Schemas["Shot"] = {
    ...(proposal?.shot ?? { characters: [], camera: "static", light: "" }),
    frame,
    motion,
  };
  return (
    <div className="editor">
      {proposal ? <p className="small muted">Proposition de Claude : rien n'est enregistré tant que vous n'avez pas cliqué.</p> : null}
      <Field label="Image de départ" hint="En anglais">
        <TextArea aria-label={`Image de départ de la scène ${number}`} value={frame} onChange={(e) => setFrame(e.target.value)} />
      </Field>
      <Field label="Mouvement" hint="En anglais">
        <TextArea aria-label={`Mouvement de la scène ${number}`} value={motion} onChange={(e) => setMotion(e.target.value)} />
      </Field>
      <div className="actions">
        <Button size="small" disabled={busy || !scene.text.trim()} onClick={onPlan}>
          Écrire le plan avec Claude
        </Button>
        <Button variant="primary" size="small" disabled={busy || !frame.trim()} onClick={() => onSave(shot, proposal?.staging ?? null)}>
          Enregistrer le plan
        </Button>
      </div>
    </div>
  );
}
