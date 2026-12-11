import { useCallback, useEffect, useState } from "react";
import { api, json, type PlatformResult, type RunResults } from "../api/client";
import { METRIC_LABELS, metricText } from "../statsLabels";

const STATUS_HINT: Record<string, string> = {
  not_fetched: "Pas encore relevé : cliquez sur « Actualiser ».",
};

/**
 * What the platforms say about the published video (read-only, by API). Opening the page asks the server for one
 * reading (it keeps a reading less than 15 minutes old); « Actualiser » always reads again.
 */
export function ResultsBlock({ run }: { run: string }) {
  const url = `/api/runs/${encodeURIComponent(run)}/stats`;
  const [results, setResults] = useState<RunResults | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const read = useCallback(
    (force: boolean) => {
      setBusy(true);
      setError(null);
      return api<RunResults>(`${url}/refresh`, json("POST", { force })).then(
        (next) => setResults(next),
        (e: Error) => setError(e.message),
      ).finally(() => setBusy(false));
    },
    [url],
  );

  useEffect(() => {
    api<RunResults>(url).then(
      (loaded) => {
        setResults(loaded);
        if (loaded.measured.length > 0) void read(false);
      },
      (e: Error) => setError(e.message),
    );
  }, [url, read]);

  if (!results || results.measured.length === 0) return error ? <p className="error small">{error}</p> : null;

  const choose = (platform: string, id: string) =>
    api<RunResults>(`${url}/${platform}/video`, json("PUT", { id })).then(
      () => read(true),
      (e: Error) => setError(e.message),
    );

  return (
    <section className="card results" aria-label="Résultats">
      <h3>Résultats</h3>
      {results.measured.map((platform) => (
        <PlatformBlock key={platform} entry={results.platforms[platform]} onChoose={(id) => choose(platform, id)} />
      ))}
      <button disabled={busy} onClick={() => void read(true)}>
        {busy ? "Lecture…" : "Actualiser"}
      </button>
      {error ? <p className="error small">{error}</p> : null}
    </section>
  );
}

function PlatformBlock({ entry, onChoose }: { entry: PlatformResult; onChoose: (id: string) => void }) {
  const expired = entry.status === "expired";
  return (
    <div className="results-platform">
      <h4>{entry.label}</h4>
      {expired ? (
        <p className="warning small">
          {entry.message} <a href="#/reglages">Reconnecter YouTube</a>
        </p>
      ) : entry.message ? (
        <p className="muted small">{entry.message}</p>
      ) : null}
      {entry.status === "not_fetched" ? <p className="muted small">{STATUS_HINT.not_fetched}</p> : null}
      {entry.status === "ambiguous" && (entry.candidates ?? []).length > 0 ? (
        <ul className="candidates" aria-label="Vidéos possibles">
          {(entry.candidates ?? []).map((candidate) => (
            <li key={candidate.id}>
              <button onClick={() => onChoose(candidate.id)}>{candidate.title || candidate.id}</button>{" "}
              <span className="muted small">{candidate.published_at.slice(0, 10)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {entry.status === "ok" ? (
        <>
          <table className="metrics">
            <tbody>
              {(entry.shown ?? []).map((name) => (
                <tr key={name}>
                  <th scope="row">{METRIC_LABELS[name] ?? name}</th>
                  <td>{metricText(entry.metrics?.[name])}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Relevé le {entry.fetched_at.replace("T", " à ").slice(0, 19)}.</p>
        </>
      ) : null}
    </div>
  );
}
