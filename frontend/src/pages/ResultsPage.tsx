import { useCallback, useEffect, useRef, useState } from "react";
import { api, json, type ResultsList, type RunResults } from "../api/client";
import { ResultsDetail } from "../components/ResultsBlock";
import { VariantComparison } from "../components/VariantComparison";
import { METRIC_LABELS, metricText } from "../statsLabels";
import { Button, LinkButton } from "../ui/Button";

/** The few figures of a platform shown on the closed line. */
const MAIN_FIGURES = 3;

/** When the freshest reading of a run was made (« 14/12 à 10:00 »), or null when nothing was read yet. */
function lastReading(run: RunResults): string | null {
  const times = run.measured
    .map((platform) => run.platforms[platform])
    .filter((entry) => entry.status === "ok" && entry.fetched_at)
    .map((entry) => entry.fetched_at)
    .sort();
  const last = times.at(-1);
  if (!last) return null;
  return `${last.slice(8, 10)}/${last.slice(5, 7)} à ${last.slice(11, 16)}`;
}

/**
 * Every published video with its last reading, one line each; a line opens on the whole detail (#231). Opening the
 * page reads files only. The network is used when a line is opened (once, the server keeps a reading less than 15
 * minutes old), by « Actualiser » on a line, or by « Tout actualiser » (one video after the other).
 */
export function ResultsPage({ open: initialOpen }: { open?: string }) {
  const [list, setList] = useState<ResultsList | null>(null);
  const [rows, setRows] = useState<Record<string, RunResults>>({});
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  /** Lines already read in this visit: opening one again does not ask the server again. */
  const read = useRef(new Set<string>());

  const url = (run: string) => `/api/runs/${encodeURIComponent(run)}/stats`;

  const refresh = useCallback(async (run: string, force: boolean): Promise<boolean> => {
    setBusy((b) => ({ ...b, [run]: true }));
    setErrors((current) => Object.fromEntries(Object.entries(current).filter(([name]) => name !== run)));
    try {
      const next = await api<RunResults>(`${url(run)}/refresh`, json("POST", { force }));
      setRows((r) => ({ ...r, [run]: { ...next, title: next.title || r[run]?.title || "" } }));
      return !next.measured.some((platform) => next.platforms[platform]?.status === "error");
    } catch (e) {
      setErrors((current) => ({ ...current, [run]: (e as Error).message }));
      return false;
    } finally {
      setBusy((b) => ({ ...b, [run]: false }));
    }
  }, []);

  const show = useCallback(
    (run: string, measured: boolean) => {
      setOpened((o) => ({ ...o, [run]: true }));
      if (measured && !read.current.has(run)) {
        read.current.add(run);
        void refresh(run, false);
      }
    },
    [refresh],
  );

  useEffect(() => {
    api<ResultsList>("/api/stats/results").then(
      (loaded) => {
        setList(loaded);
        setRows(Object.fromEntries(loaded.runs.map((run) => [run.run, run])));
        const target = loaded.runs.find((run) => run.run === initialOpen);
        if (target) show(target.run, target.measured.length > 0);
      },
      (e: Error) => setError(e.message),
    );
  }, [initialOpen, show]);

  const toggle = (run: string) => {
    if (opened[run]) setOpened((o) => ({ ...o, [run]: false }));
    else show(run, (rows[run]?.measured.length ?? 0) > 0);
  };

  const choose = async (run: string, platform: string, id: string) => {
    try {
      await api<RunResults>(`${url(run)}/${platform}/video`, json("PUT", { id }));
    } catch (e) {
      setErrors((current) => ({ ...current, [run]: (e as Error).message }));
      return;
    }
    await refresh(run, true);
  };

  /** One video after the other; the first error (quota, a task running on the video…) stops the series. */
  const refreshAll = async () => {
    setAll(true);
    for (const run of Object.keys(rows)) {
      read.current.add(run);
      if (!(await refresh(run, true))) break;
    }
    setAll(false);
  };

  const runs = list ? list.runs.map((run) => rows[run.run] ?? run) : [];
  const expired = runs.some((run) => run.measured.some((platform) => run.platforms[platform]?.status === "expired"));
  const working = all || Object.values(busy).some(Boolean);

  return (
    <section>
      <header className="page-header">
        <h2>Résultats</h2>
      </header>
      <p className="muted small">
        Chiffres relevés par les API de YouTube et d'Instagram (rien n'est saisi à la main). TikTok n'est pas mesuré :
        ses vidéos n'ont pas de ligne ici. Ouvrir cette page ne lit rien : une ligne ouverte actualise ses chiffres.
      </p>
      {expired ? (
        <p className="warning small" role="status">
          La connexion à YouTube a expiré. <a href="#/reglages">Reconnecter YouTube dans les Réglages</a>
        </p>
      ) : null}
      {error ? <p className="error">{error}</p> : null}
      {list && list.runs.length === 0 ? <p className="muted">Aucune vidéo publiée à mesurer pour l'instant.</p> : null}
      {list ? <VariantComparison list={list} /> : null}
      {runs.length > 0 ? (
        <p>
          <Button disabled={working} onClick={() => void refreshAll()}>
            {all ? "Lecture en cours…" : "Tout actualiser"}
          </Button>{" "}
          <span className="muted small">Une vidéo après l'autre, arrêt à la première erreur.</span>
        </p>
      ) : null}
      {runs.map((run) => {
        const isOpen = !!opened[run.run];
        const reading = lastReading(run);
        const toChoose = run.measured.some((platform) => run.platforms[platform]?.status === "ambiguous");
        return (
          <section className="card result-row" key={run.run} aria-label={run.title || run.run}>
            <div className="result-head">
              <LinkButton className="result-toggle"
                aria-expanded={isOpen}
                aria-label={`${isOpen ? "Fermer" : "Ouvrir"} le détail de ${run.title || run.run}`}
                onClick={() => toggle(run.run)}
              >
                {isOpen ? "▾" : "▸"}
              </LinkButton>
              <h3>
                <a href={`#/run/${encodeURIComponent(run.run)}`}>{run.title || run.run}</a>
              </h3>
              <Button disabled={working} onClick={() => void refresh(run.run, true)}>
                {busy[run.run] ? "Lecture…" : "Actualiser"}
              </Button>
            </div>
            <ul className="result-line" aria-label="Résumé">
              {run.measured.map((platform) => {
                const entry = run.platforms[platform];
                return (
                  <li key={platform}>
                    <strong>{entry.label}</strong> :{" "}
                    {entry.status === "ok"
                      ? (entry.shown ?? [])
                          .slice(0, MAIN_FIGURES)
                          .map((name) => `${METRIC_LABELS[name] ?? name} ${metricText(entry.metrics?.[name])}`)
                          .join(" · ")
                      : entry.message || "pas encore relevé."}
                  </li>
                );
              })}
              <li className="muted small">{reading ? `Relevé le ${reading}.` : "Pas encore relevé."}</li>
            </ul>
            {toChoose ? (
              <p className="warning small" role="status">
                ⚠ Vidéo à choisir : plusieurs vidéos pourraient correspondre. Ouvrez la ligne pour choisir la bonne.
              </p>
            ) : null}
            {errors[run.run] ? <p className="error small">{errors[run.run]}</p> : null}
            {isOpen ? (
              <div className="result-detail">
                <ResultsDetail results={run} reconnect={false} onChoose={(platform, id) => void choose(run.run, platform, id)} />
              </div>
            ) : null}
          </section>
        );
      })}
    </section>
  );
}
