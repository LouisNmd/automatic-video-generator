import { useEffect, useState } from "react";
import { api, json, type JobView } from "../api/client";
import { useConfirm, withConfirmation } from "../components/Confirm";
import { JobPanel } from "../components/JobPanel";

interface Theme {
  title?: string;
  hook?: string;
  angle?: string;
}

/** Waits for a task to end (themes are a short task) and returns it. */
async function finished(id: string): Promise<JobView> {
  for (;;) {
    const job = await api<JobView>(`/api/jobs/${id}`);
    if (job.status !== "running") return job;
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
}

export function NewVideoPage() {
  const [count, setCount] = useState(8);
  const [seed, setSeed] = useState("");
  const [themes, setThemes] = useState<Theme[]>([]);
  const [suggesting, setSuggesting] = useState(false);
  const [topic, setTopic] = useState("");
  const [brief, setBrief] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobView | null>(null);
  const ask = useConfirm();

  // As soon as the new run exists, its page shows the rest of the progress.
  useEffect(() => {
    if (!job) return;
    let stop = false;
    const tick = async () => {
      while (!stop) {
        const current = await api<JobView>(`/api/jobs/${job.id}`);
        if (current.run) {
          window.location.hash = `#/run/${encodeURIComponent(current.run)}`;
          return;
        }
        if (current.status !== "running") return;
        await new Promise((resolve) => setTimeout(resolve, 700));
      }
    };
    void tick();
    return () => {
      stop = true;
    };
  }, [job]);

  /** A suggestion fills the topic and the angle; both stay editable. */
  const chooseTheme = (t: Theme) => {
    setTopic(t.title ?? "");
    setBrief([t.hook ? `Accroche proposée : ${t.hook}` : "", t.angle ? `Angle : ${t.angle}` : ""].filter(Boolean).join("\n"));
  };

  const suggest = async () => {
    setSuggesting(true);
    setError(null);
    try {
      const started = await api<JobView>("/api/suggest", json("POST", { count, seed: seed || null }));
      const done = await finished(started.id);
      if (done.status !== "done") throw new Error(done.error?.message ?? "Suggestions impossibles");
      setThemes(((done.result as { themes?: Theme[] } | null)?.themes ?? []) as Theme[]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSuggesting(false);
    }
  };

  const create = async () => {
    setError(null);
    try {
      const started = await withConfirmation(ask, "Créer la vidéo", (confirmed) =>
        api<JobView>("/api/runs", json("POST", { topic, brief, confirmed })),
      );
      if (started) setJob(started);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section>
      <header className="page-header">
        <h2>Nouvelle vidéo</h2>
      </header>
      <section className="card">
        <h3>Thèmes suggérés</h3>
        <div className="row">
          <label>
            Nombre
            <input type="number" min={1} max={20} value={count} onChange={(e) => setCount(Number(e.target.value))} />
          </label>
          <label className="grow">
            Orientation (facultatif)
            <input value={seed} placeholder="ex : rois, inventions, Moyen Âge" onChange={(e) => setSeed(e.target.value)} />
          </label>
          <button onClick={suggest} disabled={suggesting}>
            {suggesting ? "Recherche…" : "Suggérer"}
          </button>
        </div>
        <p className="small muted">Claude Haiku : moins d'un centime par suggestion.</p>
        <ul className="themes">
          {themes.map((t, i) => (
            <li key={i}>
              <button className={topic === t.title ? "theme theme-chosen" : "theme"} onClick={() => chooseTheme(t)}>
                <strong>{t.title}</strong>
                <span className="small">{t.hook}</span>
                <span className="small muted">{t.angle}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="card">
        <h3>Sujet</h3>
        <label>
          Choisissez un thème ci-dessus ou écrivez votre sujet
          <textarea value={topic} onChange={(e) => setTopic(e.target.value)} rows={2} />
        </label>
        <label>
          Angle / contexte (facultatif)
          <textarea value={brief} onChange={(e) => setBrief(e.target.value)} rows={3} maxLength={1000} />
        </label>
        <p className="small muted">Précisez ce qui rend ce fait surprenant ; Claude s'en servira pour écrire le script.</p>
        <div className="actions">
          <button className="primary" disabled={!topic.trim() || !!job} onClick={create}>
            Créer la vidéo
          </button>
        </div>
        <p className="small muted">
          Seul le script est écrit. Vous le relisez, puis vous validez chaque étape (vérification des faits, voix,
          personnages, images clés, animation, montage) ; chacune ne se lance qu'après votre accord, avec son coût.
        </p>
      </section>
      {error ? <p className="error">{error}</p> : null}
      {job ? <JobPanel jobId={job.id} /> : null}
    </section>
  );
}
