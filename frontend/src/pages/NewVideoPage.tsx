import { useEffect, useRef, useState } from "react";
import { api, json, type JobView } from "../api/client";
import { useConfirm, withConfirmation } from "../components/Confirm";
import { EMOTION_LABELS } from "../components/Editors";
import { JobPanel } from "../components/JobPanel";
import { Field } from "../ui/Field";
import { TextArea } from "../ui/TextArea";
import { Button } from "../ui/Button";
import { NumberInput, TextInput } from "../ui/inputs";
import { Badge } from "../ui/Badge";
import { Panel } from "../ui/Panel";

interface Theme {
  title?: string;
  hook?: string;
  angle?: string;
  emotion?: string;
  estimated_seconds?: number;
}

const DEFAULT_DURATION: [number, number] = [35, 50];

/** The duration that suits a story of ``seconds``: a window around it, in multiples of 5 s, inside 20-90 s. */
export function suggestedDuration(seconds: number): [number, number] {
  const low = Math.max(20, 5 * Math.round((seconds - 8) / 5));
  const high = Math.min(90, Math.max(low + 5, 5 * Math.round((seconds + 8) / 5)));
  return [low, Math.min(high, low + 40)];
}

/** « plus long » / « plus court » when an estimate is more than 20 % outside the duration aimed at. */
export function durationBadge(seconds: number | undefined, [low, high]: [number, number]): string | null {
  if (!seconds) return null;
  if (seconds > high * 1.2) return "plus long que votre durée";
  if (seconds < low * 0.8) return "plus court que votre durée";
  return null;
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
  // The duration aimed at: the usual one from the settings, until the user types or a suggestion adjusts it.
  const [usual, setUsual] = useState<[number, number]>(DEFAULT_DURATION);
  const [low, setLow] = useState(String(DEFAULT_DURATION[0]));
  const [high, setHigh] = useState(String(DEFAULT_DURATION[1]));
  const [durationNote, setDurationNote] = useState<string | null>(null);
  // A duration typed by hand is never overwritten by a later click on a suggestion.
  const typed = useRef(false);

  useEffect(() => {
    api<{ values?: { project?: { target_duration_seconds?: number[] } } }>("/api/settings/form")
      .then((form) => {
        const range = form.values?.project?.target_duration_seconds;
        if (range && range.length === 2 && !typed.current) {
          setUsual([range[0], range[1]]);
          setLow(String(range[0]));
          setHigh(String(range[1]));
        }
      })
      .catch(() => undefined);
  }, []);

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
    setBrief(
      [
        t.hook ? `Accroche proposée : ${t.hook}` : "",
        t.angle ? `Angle : ${t.angle}` : "",
        t.emotion && EMOTION_LABELS[t.emotion] ? `Émotion visée : ${EMOTION_LABELS[t.emotion].toLowerCase()}` : "",
      ]
        .filter(Boolean)
        .join("\n"),
    );
    setDurationNote(null);
    if (!typed.current) {
      if (t.estimated_seconds && durationBadge(t.estimated_seconds, usual)) {
        const [a, b] = suggestedDuration(t.estimated_seconds);
        setLow(String(a));
        setHigh(String(b));
        setDurationNote(`Durée ajustée à ce sujet (~${t.estimated_seconds} s), modifiable.`);
      } else {
        setLow(String(usual[0]));
        setHigh(String(usual[1]));
      }
    }
  };

  const durationValue = (): [number, number] | null => {
    const a = Number(low);
    const b = Number(high);
    return Number.isInteger(a) && Number.isInteger(b) && a > 0 && b > 0 ? [a, b] : null;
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
        api<JobView>("/api/runs", json("POST", { topic, brief, duration: durationValue(), confirmed })),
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
      <Panel title="Thèmes suggérés" level={3}>
        <div className="row">
          <Field label="Nombre">
            <NumberInput min={1} max={20} value={count} onChange={(e) => setCount(Number(e.target.value))} />
          </Field>
          <Field className="grow" label="Orientation (facultatif)">
            <TextInput value={seed} placeholder="ex : rois, inventions, Moyen Âge" onChange={(e) => setSeed(e.target.value)} />
          </Field>
          <Button onClick={suggest} disabled={suggesting}>
            {suggesting ? "Recherche…" : "Suggérer"}
          </Button>
        </div>
        <p className="small muted">Claude Haiku : moins d'un centime par suggestion.</p>
        <ul className="themes">
          {themes.map((t, i) => (
            <li key={i}>
              <Button className={topic === t.title ? "theme theme-chosen" : "theme"} onClick={() => chooseTheme(t)}>
                <strong>{t.title}</strong>
                <span className="small">{t.hook}</span>
                <span className="small muted">{t.angle}</span>
                {t.emotion && EMOTION_LABELS[t.emotion] ? (
                  <Badge>{EMOTION_LABELS[t.emotion]}</Badge>
                ) : null}
                {t.estimated_seconds ? (
                  <span className="small muted">
                    ~{t.estimated_seconds} s
                    {durationBadge(t.estimated_seconds, durationValue() ?? usual) ? (
                      <Badge className="warn">{durationBadge(t.estimated_seconds, durationValue() ?? usual)}</Badge>
                    ) : null}
                  </span>
                ) : null}
              </Button>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title="Sujet" level={3}>
        <Field label="Choisissez un thème ci-dessus ou écrivez votre sujet">
          <TextArea value={topic} onChange={(e) => setTopic(e.target.value)} />
        </Field>
        <Field label="Angle / contexte" hint="Facultatif">
          <TextArea value={brief} onChange={(e) => setBrief(e.target.value)} maxLength={1000} />
        </Field>
        <div className="row">
          <Field label="Durée visée : minimum (s)">
            <NumberInput
              min={20}
              max={90}
              value={low}
              onChange={(e) => {
                typed.current = true;
                setDurationNote(null);
                setLow(e.target.value);
              }}
            />
          </Field>
          <Field label="maximum (s)">
            <NumberInput
              min={20}
              max={90}
              value={high}
              onChange={(e) => {
                typed.current = true;
                setDurationNote(null);
                setHigh(e.target.value);
              }}
            />
          </Field>
        </div>
        <p className="small muted">
          Laissez tel quel pour la durée habituelle ({usual[0]}-{usual[1]} s). De 20 à 90 s, 40 s d'écart au plus.
        </p>
        {durationNote ? <p className="small">{durationNote}</p> : null}
        <p className="small muted">Précisez ce qui rend ce fait surprenant ; Claude s'en servira pour écrire le script.</p>
        <div className="actions">
          <Button variant="primary" disabled={!topic.trim() || !!job} onClick={create}>
            Créer la vidéo
          </Button>
        </div>
        <p className="small muted">
          Seul le script est écrit. Vous le relisez, puis vous validez chaque étape (vérification des faits, voix,
          personnages, scènes, assemblage) ; chacune ne se lance qu'après votre accord, avec son coût.
        </p>
      </Panel>
      {error ? <p className="error">{error}</p> : null}
      {job ? <JobPanel jobId={job.id} /> : null}
    </section>
  );
}
