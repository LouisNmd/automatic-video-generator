import { useState } from "react";
import { api, json, type RunDetail, type ScriptSaved } from "../../api/client";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { Checkbox } from "../../ui/inputs";

const MAX = 1000;

type Proposed = NonNullable<NonNullable<RunDetail["rewrite"]>["scenes"]>[number];

/** A paid rewrite asked with one's own words and/or the points of the reading (#299, #360), accepted group by group. */
export function RewritePanel({
  detail,
  busy,
  instructions,
  onInstructions,
  onRewrite,
  rewriting,
  beforeSave,
  onSaved,
}: {
  detail: RunDetail;
  busy: boolean;
  instructions: string;
  onInstructions: (text: string) => void;
  onRewrite: (includePoints: boolean) => void;
  /** The rewrite is running. */
  rewriting?: boolean;
  beforeSave: () => Promise<boolean>;
  onSaved: (result: ScriptSaved) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [withPoints, setWithPoints] = useState(true);
  const [keepVoice, setKeepVoice] = useState<number[]>([]);
  const review = detail.review;
  const found = review && !review.outdated ? (review.issues ?? []).length + (review.missed ?? []).length : 0;
  const written = instructions.trim() !== "";
  const points = found > 0 && (!written || withPoints);
  const proposal = detail.rewrite;
  const groups = new Map<number, Proposed[]>();
  for (const scene of proposal?.scenes ?? []) {
    const key = scene.group ?? scene.index;
    groups.set(key, [...(groups.get(key) ?? []), scene]);
  }

  const accept = async (index: number) => {
    setError(null);
    if (!(await beforeSave())) return;
    try {
      const url = `/api/runs/${encodeURIComponent(detail.id)}/script/rewrite/accept`;
      onSaved(await api<ScriptSaved>(url, json("POST", { scene: index, silent_voice: keepVoice.includes(index) })));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const neighbour = (index: number) => {
    const scene = (detail.scenes ?? []).find((s) => s.index === index);
    return scene ? (
      <p key={index} className="small muted">
        Scène {index + 1} (inchangée) : {scene.text}
      </p>
    ) : null;
  };

  return (
    <section className="rewrite" aria-label="Réécriture du script">
      <Field label="Consignes de réécriture">
        <TextArea
          maxLength={MAX}
          value={instructions}
          placeholder="Par exemple : scène 2 moins scolaire, plus de tension au milieu."
          onChange={(e) => onInstructions(e.target.value)}
        />
      </Field>
      {found ? <p className="small">La relecture a trouvé {found} point{found > 1 ? "s" : ""}.</p> : null}
      {found && written ? (
        <label className="small">
          <Checkbox checked={withPoints} onChange={(e) => setWithPoints(e.target.checked)} /> Corriger aussi les points
          signalés
        </label>
      ) : null}
      <Button busy={rewriting} disabled={busy || (!written && !found)} onClick={() => onRewrite(points)}>
        Demander la réécriture
      </Button>
      {!written && !found ? <p className="small muted">Écrivez une consigne, ou relisez le script pour signaler des points.</p> : null}
      {proposal?.refused ? <p className="warn small">Proposition refusée : {proposal.refused}.</p> : null}
      {proposal?.instructions && (groups.size || proposal.refused) ? (
        <p className="small muted">Votre consigne : {proposal.instructions}</p>
      ) : null}
      {proposal && !proposal.refused && !groups.size && proposal.instructions ? (
        <p className="small muted">Aucune scène à changer n'est proposée.</p>
      ) : null}
      {groups.size && detail.factcheck ? <p className="small warn">Accepter une scène rend son fact-check à refaire.</p> : null}
      {[...groups.values()].map((scenes) => {
        const members = scenes.map((s) => s.index);
        const numbers = members.map((i) => i + 1).join(" et ");
        return (
          <div key={members[0]} className="card">
            {neighbour(Math.min(...members) - 1)}
            {scenes.map((scene) => (
              <div key={scene.index}>
                <p className="small muted">
                  Scène {scene.index + 1}, avant : {scene.before}
                </p>
                <p className="small">Après : {scene.after}</p>
                {scene.reason ? <p className="small muted">Raccord : {scene.reason}</p> : null}
              </div>
            ))}
            {neighbour(Math.max(...members) + 1)}
            {scenes[0].voice_note ? <p className="small warn">{scenes[0].voice_note}</p> : null}
            {scenes[0].voice_silent ? (
              <label className="small">
                <Checkbox
                  checked={keepVoice.includes(members[0])}
                  onChange={(e) => setKeepVoice(e.target.checked ? [...keepVoice, members[0]] : keepVoice.filter((i) => i !== members[0]))}
                />{" "}
                La prononciation ne change pas : garder la voix
              </label>
            ) : null}
            <Button disabled={busy} onClick={() => accept(members[0])}>
              {members.length > 1 ? `Accepter ensemble les scènes ${numbers}` : `Accepter la scène ${numbers}`}
            </Button>
          </div>
        );
      })}
      {error ? <p className="error small">{error}</p> : null}
    </section>
  );
}
