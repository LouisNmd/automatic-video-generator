import { useState } from "react";
import { mediaUrl, type AmbienceView, type JobView, type SceneAmbience } from "../../api/client";
import { formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Checkbox, TextInput } from "../../ui/inputs";
import { generateAmbience, removeAmbience, setAmbienceEnabled, setAmbienceText } from "../../api/scenes";

export const AMBIENCE_HELP = "Décrivez le son ; il est traduit en anglais puis généré par ElevenLabs.";

type Task = (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;

/** « 4,2 s » */
const seconds = (value: number) => `${value.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} s`;

interface Props {
  run: string;
  scene: number;
  view: AmbienceView | null;
  busy: boolean;
  task: Task;
  onChanged: (view: AmbienceView) => void;
  onError: (message: string | null) => void;
}

/** The background sound of one scene (#276): typed in French, translated and generated on demand. */
export function AmbienceBlock({ run, scene, view, busy, task, onChanged, onError }: Props) {
  const found = view?.scenes?.find((s) => s.scene === scene);
  const number = scene + 1;
  if (!view) return null;
  if (!view.available || !found) {
    return (
      <div className="ambience">
        <strong className="small">Bruitage de la scène {number}</strong>
        <p className="small muted">{view.reason ?? "Générez d'abord la voix."}</p>
      </div>
    );
  }
  return (
    <AmbienceFields
      key={`${run}:${scene}`}
      run={run}
      sound={found}
      busy={busy}
      task={task}
      onChanged={onChanged}
      onError={onError}
    />
  );
}

function AmbienceFields({
  run,
  sound,
  busy,
  task,
  onChanged,
  onError,
}: Omit<Props, "scene" | "view"> & { sound: SceneAmbience }) {
  const number = sound.scene + 1;
  
  const [draft, setDraft] = useState<string | null>(null);
  // The task asked for here: seen busy once, it is over when the run is free again.
  const [started, setStarted] = useState<"asked" | "running" | null>(null);
  if (started === "asked" && busy) setStarted("running");
  if (started === "running" && !busy) setStarted(null);
  const text = draft ?? sound.text ?? "";
  const made = sound.state === "ready" || sound.state === "short";

  const change = async (send: () => Promise<AmbienceView>) => {
    onError(null);
    try {
      onChanged(await send());
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const generate = () => {
    // A new draw when the sound already comes from this very text; else the text changed.
    const again = made && text.trim() === (sound.text ?? "");
    return task(`${made ? "Régénérer" : "Générer"} le bruitage de la scène ${number}`, async (confirmed) => {
      const job = await generateAmbience(run, sound.scene, again, { text, confirmed });
      setStarted("asked");
      return job;
    });
  };

  const why = !text.trim() ? "Décrivez d'abord le son." : null;
  return (
    <div className="ambience">
      <label className="small">
        Bruitage de la scène {number} <span className="muted">({seconds(sound.seconds)})</span>
        <TextInput
          value={text}
          maxLength={200}
          placeholder="mouettes, vagues contre la coque"
          disabled={busy}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => {
            if (draft !== null && draft !== sound.text) void change(() => setAmbienceText(run, sound.scene, draft));
          }}
        />
      </label>
      <p className="small muted">{AMBIENCE_HELP}</p>
      {sound.state === "removed" ? <p className="small muted">Bruitage retiré (le fichier est gardé).</p> : null}
      <div className="actions">
        <Button size="small" disabled={busy || why !== null} onClick={generate}>
          {made ? "Régénérer" : "Générer le bruitage"} (≈ {formatUsd(sound.estimate_usd)})
        </Button>
        {why ? <span className="small muted">{why}</span> : null}
      </div>
      {started !== null ? (
        <p className="small" role="status">
          <span className="wave-loading ambience-loading" aria-hidden="true">
            {Array.from({ length: 6 }, (_, i) => (
              <span key={i} style={{ animationDelay: `${i * 90}ms` }} />
            ))}
          </span>{" "}
          Génération du bruitage…
        </p>
      ) : null}
      {made && sound.audio ? (
        <>
          <audio controls preload="none" src={mediaUrl(run, sound.audio)} aria-label={`Bruitage de la scène ${number}`} />
          <p className="small muted">
            Envoyé à ElevenLabs : {sound.english}
            {sound.translated === false ? " (traduction impossible : votre texte a été envoyé tel quel)" : ""}
          </p>
          <div className="actions">
            <label className="small">
              <Checkbox
                checked={sound.enabled ?? true}
                disabled={busy}
                onChange={(e) => change(() => setAmbienceEnabled(run, sound.scene, e.target.checked))}
              />{" "}
              Utiliser dans la vidéo
            </label>
            <Button size="small" disabled={busy} onClick={() => change(() => removeAmbience(run, sound.scene))}>
              Retirer
            </Button>
          </div>
        </>
      ) : null}
      {(sound.warnings ?? []).map((warning) => (
        <p key={warning} className="warn small">
          {warning}
        </p>
      ))}
    </div>
  );
}
