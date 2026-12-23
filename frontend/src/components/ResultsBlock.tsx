import { useCallback, useEffect, useState } from "react";
import { api, json, type PlatformResult, type RunResults } from "../api/client";
import { BEAT_LABELS } from "../labels";
import { METRIC_LABELS, metricText } from "../statsLabels";
import { Button } from "../ui/Button";
import { Panel } from "../ui/Panel";
import { Table } from "../ui/Table";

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
    <Panel title="Résultats" level={3} className="results" aria-label="Résultats">
      <ResultsDetail results={results} onChoose={choose} />
      <Button disabled={busy} onClick={() => void read(true)}>
        {busy ? "Lecture…" : "Actualiser"}
      </Button>
      {error ? <p className="error small">{error}</p> : null}
    </Panel>
  );
}

/**
 * Everything the platforms said about one video: the average reach on the scenes, one table per platform, the live
 * numbers, the reason of each missing figure, the retention note and the sampling margin. Shared by the block of the
 * video page and by the « Résultats » page (#231): one component, no second copy.
 */
export function ResultsDetail({
  results,
  onChoose,
  reconnect = true,
}: {
  results: RunResults;
  onChoose: (platform: string, id: string) => void;
  /** Show the link to the settings under an expired authorisation (the results page says it once, at the top). */
  reconnect?: boolean;
}) {
  return (
    <>
      <ReachBlock results={results} />
      {results.measured.map((platform) => (
        <PlatformBlock
          key={platform}
          entry={results.platforms[platform]}
          reconnect={reconnect}
          onChoose={(id) => onChoose(platform, id)}
        />
      ))}
    </>
  );
}

function PlatformBlock({ entry, onChoose, reconnect }: { entry: PlatformResult; onChoose: (id: string) => void; reconnect: boolean }) {
  const expired = entry.status === "expired";
  return (
    <div className="results-platform">
      <h4>{entry.label}</h4>
      {expired ? (
        <p className="warning small">
          {entry.message} {reconnect ? <a href="#/reglages">Reconnecter YouTube</a> : null}
        </p>
      ) : entry.message ? (
        <p className="muted small">{entry.message}</p>
      ) : null}
      {entry.status === "not_fetched" ? <p className="muted small">{STATUS_HINT.not_fetched}</p> : null}
      {entry.status === "ambiguous" && (entry.candidates ?? []).length > 0 ? (
        <ul className="candidates" aria-label="Vidéos possibles">
          {(entry.candidates ?? []).map((candidate) => (
            <li key={candidate.id}>
              <Button onClick={() => onChoose(candidate.id)}>{candidate.title || candidate.id}</Button>{" "}
              <span className="muted small">{candidate.published_at.slice(0, 10)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {entry.status === "ok" ? (
        <>
          <Table className="metrics">
            <tbody>
              {(entry.shown ?? []).map((name) => (
                <tr key={name}>
                  <th scope="row">{METRIC_LABELS[name] ?? name}</th>
                  <td>
                    {metricText(entry.metrics?.[name])}
                    {entry.metrics?.[name] == null && entry.missing?.[name] ? (
                      <small className="muted missing-reason"> {entry.missing[name]}</small>
                    ) : null}
                  </td>
                </tr>
              ))}
              {entry.stayed_percent != null ? (
                <tr>
                  <th scope="row">Part restée après les premières secondes (estimation)</th>
                  <td>
                    {entry.stayed_percent.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %
                    {entry.stayed_margin != null ? ` ± ${entry.stayed_margin.toLocaleString("fr-FR")} points` : ""}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </Table>
          {entry.stayed_percent != null ? (
            <p className="muted small">
              Vues engagées ÷ vues. Les relectures en boucle comptent dans les vues et font baisser ce chiffre. À peu de
              vues, il est imprécis : l'écart indiqué n'est que l'incertitude d'échantillon, pas une erreur de mesure.
            </p>
          ) : null}
          <LiveNumbers entry={entry} />
          {entry.retention_note ? <p className="muted small">Courbe de rétention : {entry.retention_note}</p> : null}
          <p className="muted small">Relevé le {entry.fetched_at.replace("T", " à ").slice(0, 19)}.</p>
        </>
      ) : null}
    </div>
  );
}

const LIVE_LABELS: Record<string, string> = { views: "Vues", likes: "J'aime", comments: "Commentaires" };

/** The numbers read live from YouTube's Data API: available at once, before the detailed figures are published. */
function LiveNumbers({ entry }: { entry: PlatformResult }) {
  const live = entry.live ?? {};
  const names = Object.keys(live);
  if (names.length === 0) return null;
  const gap = entry.metrics?.views != null && live.views != null && entry.metrics.views !== live.views;
  return (
    <>
      <Table className="metrics live" aria-label="Chiffres en direct">
        <caption className="muted small">
          En direct{entry.live_fetched_at ? ` (relevé à ${entry.live_fetched_at.slice(11, 16)})` : ""}
        </caption>
        <tbody>
          {names.map((name) => (
            <tr key={name}>
              <th scope="row">{LIVE_LABELS[name] ?? name}</th>
              <td>
                {metricText(live[name])}
                {live[name] == null && entry.missing?.[`live_${name}`] ? (
                  <small className="muted missing-reason"> {entry.missing[`live_${name}`]}</small>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      {gap ? (
        <p className="muted small">
          Le chiffre en direct est cumulé jusqu’à maintenant ; le chiffre détaillé s’arrête au dernier jour traité par
          YouTube : l’écart est normal.
        </p>
      ) : null}
    </>
  );
}

/** Where the average viewer stops, projected on the scenes (#104). Nothing without the timings of the voice. */
function ReachBlock({ results }: { results: RunResults }) {
  const scenes = results.scenes ?? [];
  const reach = results.reach ?? {};
  const platforms = Object.keys(reach);
  if (scenes.length === 0 || platforms.length === 0) return null;
  const skip = results.platforms.instagram?.metrics?.reels_skip_rate;
  const total = results.duration || 1;
  return (
    <div className="results-reach">
      {platforms.map((platform) => {
        const found = reach[platform];
        const beat = BEAT_LABELS[found.beat] ?? found.beat;
        return (
          <div key={platform}>
            <p>
              {results.platforms[platform]?.label} : en moyenne, le spectateur{" "}
              {found.through
                ? "regarde la vidéo jusqu’au bout (ou la revoit)"
                : `s’arrête pendant la scène ${found.scene + 1}${beat ? ` (${beat.toLowerCase()})` : ""}`}
              , après {found.seconds} s, soit {found.percent} % de la vidéo.
            </p>
            <ol className="reach-strip" aria-label={`Scènes de la vidéo, repère ${platform}`}>
              {scenes.map((scene) => (
                <li
                  key={scene.index}
                  style={{ width: `${(scene.duration / total) * 100}%` }}
                  aria-current={!found.through && scene.index === found.scene ? "true" : undefined}
                  title={`Scène ${scene.index + 1}${scene.beat ? ` : ${BEAT_LABELS[scene.beat] ?? scene.beat}` : ""}`}
                >
                  {!found.through && scene.index === found.scene ? "▼" : ""}
                  {scene.index + 1}
                </li>
              ))}
            </ol>
          </div>
        );
      })}
      {typeof skip === "number" ? (
        <p>
          Accroche (Instagram) : {Math.round(skip * 100)} % des vues sont passées dans les 3 premières secondes.
        </p>
      ) : null}
      <p className="muted small">
        Une moyenne ne dit pas où les gens partent : 12 s de moyenne, c’est soit « tous partent vers 12 s », soit « la
        moitié à 2 s, l’autre à 22 s ». Un taux de passage élevé avec une moyenne correcte : accroche faible, récit qui
        tient. Un taux de passage bas avec une moyenne courte : le récit décroche.
      </p>
    </div>
  );
}
