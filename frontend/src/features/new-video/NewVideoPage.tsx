import { useEffect, useRef, useState } from "react";
import { type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { useConfirm, useConfirmText, withConfirmation } from "../../shared/Confirm";
import { EMOTION_LABELS } from "../../shared/Editors";
import { JobPanel } from "../../shared/JobPanel";
import { Field } from "../../ui/Field";
import { TextArea } from "../../ui/TextArea";
import { Button } from "../../ui/Button";
import { NumberInput, Select, TextInput } from "../../ui/inputs";
import { Badge } from "../../ui/Badge";
import { Disclosure } from "../../ui/Disclosure";
import { Panel } from "../../ui/Panel";
import { getJob } from "../../api/jobs";
import { settingsForm } from "../../api/settings";
import { lastThemes, suggestThemes } from "../../api/app";
import { createRun } from "../../api/runs";

type Themes = components["schemas"]["SuggestedThemes"];
type Theme = components["schemas"]["Theme"];

const ANGLE_MAX = 500;
const CONTEXT_MAX = 1500;
const EMPTY = { topic: "", angle: "", context: "", emotion: "" };

/** Waits for a task to end (themes are a short task) and returns it. */
async function finished(id: string): Promise<JobView> {
  for (;;) {
    const job = await getJob(id);
    if (job.status !== "running") return job;
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
}

const words = (text: string) => new Set(text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 3));

/** The working name of a theme only follows its subject while most of the theme's words are still there. */
function stillAbout(subject: string, from: string): boolean {
  const now = words(subject);
  const before = [...words(from)];
  return before.filter((w) => now.has(w)).length >= before.length / 2;
}

const counter = (text: string, max: number) => (text.length >= max * 0.8 ? `${text.length} / ${max} caractères` : undefined);

export function NewVideoPage() {
  const [count, setCount] = useState(8);
  const [seed, setSeed] = useState("");
  const [list, setList] = useState<Themes | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobView | null>(null);
  const [duration, setDuration] = useState<number[] | null>(null);
  const ask = useConfirm();
  const askText = useConfirmText();
  /** The theme the fields were filled from, if any. */
  const chosen = useRef<Theme | null>(null);

  useEffect(() => {
    settingsForm<{ values?: { project?: { target_duration_seconds?: number[] } } }>()
      .then((f) => setDuration(f.values?.project?.target_duration_seconds ?? null))
      .catch(() => undefined);
    lastThemes<Themes | null>()
      .then((last) => setList((current) => current ?? (last?.themes ? last : null)))
      .catch(() => undefined);
  }, []);

  // As soon as the new run exists, its page shows the rest of the progress.
  useEffect(() => {
    if (!job) return;
    let stop = false;
    const tick = async () => {
      while (!stop) {
        const current = await getJob(job.id);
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

  const filledBy = (t: Theme) => ({ topic: t.subject, angle: t.angle, context: t.context, emotion: t.emotion ?? "" });

  /** A theme fills the four fields, which stay editable; what was typed by hand is only replaced on a yes. */
  const chooseTheme = async (t: Theme) => {
    const before = chosen.current ? filledBy(chosen.current) : EMPTY;
    const typed = (Object.keys(EMPTY) as (keyof typeof EMPTY)[]).some((k) => form[k].trim() && form[k] !== before[k]);
    if (typed && !(await askText("Remplacer votre texte ?", "Les champs que vous avez écrits seront remplacés par ce thème.", "Remplacer"))) {
      return;
    }
    chosen.current = t;
    setForm(filledBy(t));
  };

  const suggest = async () => {
    setError(null);
    try {
      const started = await withConfirmation(ask, "Suggérer des thèmes", (confirmed) =>
        suggestThemes({ count, seed: seed || null, confirmed }),
      );
      if (!started) return;
      setSuggesting(true);
      const done = await finished(started.id);
      if (done.status !== "done") throw new Error(done.error?.message ?? "Suggestions impossibles");
      setList(done.result as unknown as Themes);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSuggesting(false);
    }
  };

  const create = async (allInOne = false) => {
    setError(null);
    const from = chosen.current;
    const title = from && stillAbout(form.topic, from.subject) ? from.title : "";
    try {
      const started = await withConfirmation(ask, allInOne ? "Tout faire d'une traite" : "Créer la vidéo", (confirmed) =>
        createRun({ ...form, title, confirmed, ...(allInOne ? { all_in_one: true } : {}) }),
      );
      if (started) setJob(started);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const themes = list?.themes ?? [];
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
          <Button onClick={suggest} busy={suggesting}>
            {suggesting ? "Recherche…" : "Suggérer"}
          </Button>
        </div>
        {list?.date ? <p className="small muted">Liste du {new Date(list.date).toLocaleDateString("fr-FR")}.</p> : null}
        {list && themes.length < list.requested ? (
          <p className="small muted">
            Thèmes gardés : {themes.length} sur {list.requested} demandés, les autres étaient ambigus ou déjà faits.
          </p>
        ) : null}
        {list && list.reviewed === false ? <p className="small warn">Thèmes non relus : la relecture a échoué.</p> : null}
        <ul className="themes">
          {themes.map((t, i) => (
            <li key={i} className={form.topic === t.subject ? "theme theme-chosen" : "theme"}>
              <strong>{t.title}</strong>
              <span className="small">{t.subject}</span>
              <span className="small muted">{t.angle}</span>
              <Disclosure title="Lire le contexte">
                <p className="small">{t.context}</p>
              </Disclosure>
              <span>
                {t.emotion && EMOTION_LABELS[t.emotion] ? <Badge>{EMOTION_LABELS[t.emotion]}</Badge> : null}{" "}
                <Badge>Non vérifié</Badge>
              </span>
              <Button size="small" onClick={() => chooseTheme(t)}>
                Choisir ce thème
              </Button>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title="Sujet" level={3}>
        <Field label="Sujet" hint="Choisissez un thème ci-dessus ou écrivez le vôtre">
          <TextArea value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })} />
        </Field>
        <Field label="Angle" hint="Facultatif : comment raconter l'histoire" counter={counter(form.angle, ANGLE_MAX)}>
          <TextArea value={form.angle} maxLength={ANGLE_MAX} onChange={(e) => setForm({ ...form, angle: e.target.value })} />
        </Field>
        <Field label="Contexte" hint="Facultatif : ce qu'il faut savoir" counter={counter(form.context, CONTEXT_MAX)}>
          <TextArea value={form.context} maxLength={CONTEXT_MAX} onChange={(e) => setForm({ ...form, context: e.target.value })} />
        </Field>
        <Field label="Émotion visée">
          <Select value={form.emotion} onChange={(e) => setForm({ ...form, emotion: e.target.value })}>
            <option value="">Automatique</option>
            {Object.entries(EMOTION_LABELS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
        {duration ? (
          <p className="small muted">
            Durée : {duration[0]}-{duration[1]} s (<a href="#/reglages">réglages</a>).
          </p>
        ) : null}
        <div className="actions">
          <Button disabled={!form.topic.trim() || !!job} onClick={() => create(true)}>
            Tout faire d'une traite
          </Button>
          <Button variant="primary" busy={!!job} disabled={!form.topic.trim()} onClick={() => create()}>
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
