import { useEffect, useState } from "react";
import { type MusicLibrary } from "../../api/client";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { finished } from "../../waitJob";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { NumberInput, Select, TextInput } from "../../ui/inputs";
import { Panel } from "../../ui/Panel";
import { Notice } from "../../ui/Notice";
import { EmptyState } from "../../ui/EmptyState";
import { SentText } from "../../shared/FrenchField";
import { generateMusic, keepMusic, musicLibrary, musicSampleUrl, removeMusic } from "../../api/music";

const FREE = "Libre";

/** Instrumental music generated with Eleven Music: listen, keep the good ones in the music folder. */
export function MusicSection() {
  const [library, setLibrary] = useState<MusicLibrary | null>(null);
  const [mood, setMood] = useState("");
  const [prompt, setPrompt] = useState("");
  const [seconds, setSeconds] = useState(60);
  const [title, setTitle] = useState("");
  const [trial, setTrial] = useState<{ name: string; url: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = useConfirm();

  useEffect(() => {
    musicLibrary().then(
      (loaded) => {
        const first = Object.keys(loaded.prompts)[0] ?? "";
        setLibrary(loaded);
        setMood(first);
        setPrompt(loaded.prompts[first] ?? "");
        setSeconds(loaded.default_seconds);
      },
      (e: Error) => setError(e.message),
    );
  }, []);

  if (!library) return error ? <p className="error">{error}</p> : null;

  const chooseMood = (next: string) => {
    setMood(next);
    if (next !== FREE) setPrompt(library.prompts[next] ?? "");
  };

  const today = () => new Date().toISOString().slice(0, 10);

  const generate = async () => {
    setError(null);
    setBusy(true);
    try {
      const job = await withConfirmation(ask, "Générer une musique", (confirmed) =>
        generateMusic({ prompt, seconds, confirmed }),
      );
      if (!job) return;
      const done = await finished(job.id);
      const sample = (done.result as { sample?: string } | null)?.sample;
      if (done.status !== "done" || !sample) throw new Error(done.error?.message ?? "Génération impossible");
      setTrial({ name: sample, url: musicSampleUrl(sample) });
      setTitle(`${mood === FREE ? "Musique" : mood} ${today()}`);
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
      setLibrary(await keepMusic(trial.name, title));
      setTrial(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const remove = async (name: string) => {
    setError(null);
    try {
      setLibrary(await removeMusic(name));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Panel title="Musiques" level={3} className="music-section" aria-label="Musiques">
      <p className="small muted">{library.licence}</p>
      <p className="small muted">
        {library.folder
          ? `Les musiques gardées vont dans ${library.folder} : elles apparaissent au Montage de chaque vidéo.`
          : `Aucun dossier de musiques n'est réglé : au premier « Garder », l'app crée ${library.create_folder} et l'enregistre dans les réglages du Montage.`}{" "}
        Environ 0,15 $ la minute.
      </p>
      {library.unavailable ? <Notice tone="attention">{library.unavailable}</Notice> : null}
      <div className="row">
        <Field label="Ambiance">
          <Select value={mood} onChange={(e) => chooseMood(e.target.value)}>
            {Object.keys(library.prompts).map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
            <option value={FREE}>{FREE}</option>
          </Select>
        </Field>
        <Field label="Durée (s)">
          <NumberInput
            min={library.min_seconds}
            max={library.max_seconds}
            step={5}
            value={seconds}
            onChange={(e) => setSeconds(Number(e.target.value))}
          />
        </Field>
      </div>
      <Field label="Description de la musique" hint="En français, traduite à la génération (≈ 0,0001 $), sans nom d'artiste">
        <TextArea value={prompt} onChange={(e) => setPrompt(e.target.value)} />
      </Field>
      {library.prompts[mood] === prompt ? (
        <SentText english={library.prompts_sent[mood] ?? ""} french={prompt} service="à Eleven Music" />
      ) : null}
      <div className="actions">
        <Button variant="primary" disabled={busy || !prompt.trim() || !!library.unavailable} onClick={() => generate()}>
          {busy ? "Génération…" : trial ? "Une autre version" : "Générer"}
        </Button>
      </div>
      {trial ? (
        <div>
          <audio controls autoPlay src={trial.url} aria-label="Essai de musique" />
          <Field label="Titre">
            <TextInput value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Button disabled={busy || !title.trim()} onClick={() => keep()}>
            Garder cette musique
          </Button>
        </div>
      ) : null}
      {error ? <p className="error">{error}</p> : null}
      <h4>Musiques gardées</h4>
      {library.musics.length === 0 ? <EmptyState title={<>Aucune musique générée gardée.</>} /> : null}
      <ul className="music-kept">
        {library.musics.map((music) => (
          <li key={music.name}>
            <strong>{music.title}</strong> <span className="muted small">({Math.round(music.seconds)} s)</span>{" "}
            <audio controls preload="none" src={music.listen_url} aria-label={`Écouter ${music.title}`} />{" "}
            <Button size="small" onClick={() => remove(music.name)}>
              Retirer
            </Button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
