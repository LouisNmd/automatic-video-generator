import type { PlanProposal } from "../../shared/board";
import { useState } from "react";
import { type RunDetail, type SceneView, type Schemas } from "../../api/client";
import { sceneNumber } from "../../format";
import { useConfirmText } from "../../shared/Confirm";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";
import { FrenchField } from "../../shared/FrenchField";
import { useUnsaved } from "../../shared/drafts";
import { addScene, moveScene, removeScene, saveScenePlan } from "../../api/script";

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
  

  const send = async (change: () => Promise<Schemas["Restructured"]>) => {
    setError(null);
    if (!(await beforeSave())) return false;
    try {
      const result = await change();
      setWarnings(result.warnings ?? []);
      onChanged();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  const remove = async (scene: SceneView) => {
    const number = sceneNumber(scene.index);
    if (await confirm(`Supprimer la scène ${number} ?`, "Son texte et ses affirmations seront retirés du script.", "Supprimer")) {
      await send(() => removeScene(detail.id, scene.index));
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
                    <Button size="small" disabled={busy || !position?.up} onClick={() => send(() => moveScene(detail.id, scene.index, "up"))} aria-label={`Monter la scène ${number}`}>
                      Monter
                    </Button>
                    <Button size="small" disabled={busy || !position?.down} onClick={() => send(() => moveScene(detail.id, scene.index, "down"))} aria-label={`Descendre la scène ${number}`}>
                      Descendre
                    </Button>
                    <Button size="small" disabled={busy || !position || !!position.delete} title={position?.delete ?? undefined} onClick={() => remove(scene)} aria-label={`Supprimer la scène ${number}`}>
                      Supprimer
                    </Button>
                    <AddScene number={number} beats={beats} busy={busy} onAdd={(beat) => send(() => addScene(detail.id, i + 1, beat))} />
                  </div>
                  {position?.delete ? <p className="small muted">{position.delete}</p> : null}
                  {!scene.shot?.frame || proposal?.scene === scene.index ? (
                    <PlanForm
                      key={proposal?.scene === scene.index ? proposal.seq : "manual"}
                      scene={scene}
                      busy={busy}
                      proposal={proposal?.scene === scene.index ? proposal : null}
                      onPlan={() => onPlan(scene.index)}
                      onSave={(shot, staging, french) => send(() => saveScenePlan(detail.id, scene.index, shot, staging, french))}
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
  onSave: (shot: Schemas["Shot"], staging: Schemas["Staging"] | null, french: Record<string, string>) => Promise<boolean>;
}) {
  const shownFrame = proposal?.frame_fr || (proposal?.shot.frame ?? "");
  const shownMotion = proposal?.motion_fr || (proposal?.shot.motion ?? "");
  const [frame, setFrame] = useState(shownFrame);
  const [motion, setMotion] = useState(shownMotion);
  const number = sceneNumber(scene.index);
  // The shot keeps the English of the proposal; what was typed goes apart, to be translated.
  const shot: Schemas["Shot"] = {
    ...(proposal?.shot ?? { characters: [], camera: "static", light: "", frame: "", motion: "", motion_fr: "" }),
  };
  const french = {
    ...(frame !== shownFrame ? { frame_fr: frame } : {}),
    ...(motion !== shownMotion ? { motion_fr: motion } : {}),
  };
  // Kept when leaving the page is asked about (#311).
  useUnsaved(
    `plan:${scene.index}`,
    Object.keys(french).length > 0,
    () => onSave(shot, proposal?.staging ?? null, french),
    () => {
      setFrame(shownFrame);
      setMotion(shownMotion);
    },
  );
  return (
    <div className="editor">
      {proposal ? <p className="small muted">Proposition de Claude : rien n'est enregistré tant que vous n'avez pas cliqué.</p> : null}
      <FrenchField
        label="Image de départ"
        ariaLabel={`Image de départ de la scène ${number}`}
        value={frame}
        onChange={setFrame}
        english={proposal?.shot.frame}
        french={proposal?.frame_fr}
      />
      <FrenchField
        label="Mouvement"
        ariaLabel={`Mouvement de la scène ${number}`}
        value={motion}
        onChange={setMotion}
        english={proposal?.shot.motion}
        french={proposal?.motion_fr}
        service="pour l'animation"
      />
      <div className="actions">
        <Button size="small" disabled={busy || !scene.text.trim()} onClick={onPlan}>
          Écrire le plan avec Claude
        </Button>
        <Button variant="primary" size="small" disabled={busy || !frame.trim()} onClick={() => onSave(shot, proposal?.staging ?? null, french)}>
          Enregistrer le plan
        </Button>
      </div>
    </div>
  );
}
