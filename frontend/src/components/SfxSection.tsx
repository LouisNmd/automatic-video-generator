import { useEffect, useState } from "react";
import { api, json, type JobView, type SfxLibrary } from "../api/client";
import { useConfirm, withConfirmation } from "./Confirm";
import { finished } from "../waitJob";

const KINDS: Record<string, string> = { whoosh: "Whoosh (aux coupes)", impact: "Impact (mot clé)", riser: "Montée (avant le retournement)" };
/** Beyond this the hit of the sound risks being badly placed (the app knows no peak for a sound of the user). */
const LONG_SECONDS = 4;

/** Sound effects generated with ElevenLabs: listen, keep the good ones in the folder shared by every video. */
export function SfxSection() {
  const [library, setLibrary] = useState<SfxLibrary | null>(null);
  const [kind, setKind] = useState("whoosh");
  const [prompt, setPrompt] = useState("");
  const [seconds, setSeconds] = useState(0.8);
  const [trial, setTrial] = useState<{ name: string; url: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = useConfirm();

  useEffect(() => {
    api<SfxLibrary>("/api/sfx").then(
      (loaded) => {
        setLibrary(loaded);
        setPrompt(loaded.prompts.whoosh ?? "");
        setSeconds(loaded.default_seconds.whoosh ?? 1);
      },
      (e: Error) => setError(e.message),
    );
  }, []);

  if (!library) return error ? <p className="error">{error}</p> : null;

  const chooseKind = (next: string) => {
    setKind(next);
    setPrompt(library.prompts[next] ?? "");
    setSeconds(library.default_seconds[next] ?? 1);
  };

  const generate = async () => {
    setError(null);
    setBusy(true);
    try {
      const job = await withConfirmation(ask, "Générer un bruitage", (confirmed) =>
        api<JobView>("/api/sfx/generate", json("POST", { kind, prompt, duration: seconds, confirmed })),
      );
      if (!job) return;
      const done = await finished(job.id);
      const sample = (done.result as { sample?: string } | null)?.sample;
      if (done.status !== "done" || !sample) throw new Error(done.error?.message ?? "Génération impossible");
      setTrial({ name: sample, url: `/api/sfx/samples/${encodeURIComponent(sample)}?t=${Date.now()}` });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const keep = async () => {
    if (!trial) return;
    setError(null);
    try {
      setLibrary(await api<SfxLibrary>("/api/sfx/keep", json("POST", { sample: trial.name, kind })));
      setTrial(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const remove = async (soundKind: string, name: string) => {
    setError(null);
    try {
      setLibrary(await api<SfxLibrary>("/api/sfx/remove", json("POST", { kind: soundKind, name })));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section className="card sfx-section" aria-label="Bruitages">
      <h3>Bruitages</h3>
      <p className="small muted">
        Générés par ElevenLabs (environ 0,002 $ la seconde). Les sons gardés vont dans <code>{library.folder}</code>, pour toutes
        les vidéos. <strong>Garder un son remplace les sons de l'app pour ce type.</strong>
      </p>
      {library.warning ? <p className="banner warn">{library.warning}</p> : null}
      <div className="row">
        <label>
          Type
          <select value={kind} onChange={(e) => chooseKind(e.target.value)}>
            {Object.entries(KINDS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Durée (s)
          <input
            type="number"
            min={library.min_seconds}
            max={library.max_seconds}
            step={0.1}
            value={seconds}
            onChange={(e) => setSeconds(Number(e.target.value))}
          />
        </label>
      </div>
      <label>
        Description du son (en anglais de préférence)
        <textarea rows={2} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
      </label>
      {seconds > LONG_SECONDS ? (
        <p className="small warn">Au-delà de 4 s, le coup du son risque d'être mal placé dans la vidéo.</p>
      ) : null}
      <div className="actions">
        <button className="primary" disabled={busy || !prompt.trim()} onClick={() => void generate()}>
          {busy ? "Génération…" : trial ? "Une autre variante" : "Générer"}
        </button>
        {trial ? (
          <button disabled={busy} onClick={() => void keep()}>
            Garder ({KINDS[kind]?.split(" ")[0].toLowerCase()})
          </button>
        ) : null}
      </div>
      {trial ? <audio controls autoPlay src={trial.url} aria-label="Essai" /> : null}
      {error ? <p className="error">{error}</p> : null}
      <h4>Sons gardés</h4>
      {library.sounds.length === 0 ? <p className="empty small">Aucun son gardé : les sons de l'app sont utilisés.</p> : null}
      <ul className="sfx-kept">
        {library.sounds.map((sound) => (
          <li key={`${sound.kind}/${sound.name}`}>
            <strong>{KINDS[sound.kind]?.split(" ")[0] ?? sound.kind}</strong> — {sound.prompt || sound.name}{" "}
            <span className="muted small">({sound.seconds} s)</span>
            {sound.too_long ? <span className="small warn"> trop long : le coup risque d'être mal placé</span> : null}{" "}
            <audio controls preload="none" src={sound.listen_url} aria-label={`Écouter ${sound.name}`} />{" "}
            <button className="small" onClick={() => void remove(sound.kind, sound.name)}>
              Retirer
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
