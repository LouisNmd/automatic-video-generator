import { useEffect, useState } from "react";
import { api, json, mediaUrl, type JobView, type PublishPreview } from "../api/client";
import { PLATFORM_LABELS } from "../format";

/** What will be published, where, and the explicit "Publier" click. Nothing is sent without it. */
export function PublishDialog({ run, onClose, onStarted }: { run: string; onClose: () => void; onStarted: (job: JobView) => void }) {
  const [preview, setPreview] = useState<PublishPreview | null>(null);
  const [chosen, setChosen] = useState<Record<string, boolean>>({});
  const [force, setForce] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<PublishPreview>(`/api/runs/${encodeURIComponent(run)}/publish`).then(
      (p) => {
        setPreview(p);
        setChosen(Object.fromEntries((p.platforms ?? []).map((pl) => [pl.platform, pl.default && pl.ready && !pl.published_url])));
      },
      (e: Error) => setError(e.message),
    );
  }, [run]);

  const platforms = Object.entries(chosen).filter(([, on]) => on).map(([p]) => p);
  const republish = (preview?.platforms ?? []).some((p) => chosen[p.platform] && p.published_url);

  const publish = async () => {
    setError(null);
    try {
      onStarted(await api<JobView>(`/api/runs/${encodeURIComponent(run)}/publish`, json("POST", { platforms, force, confirmed: true })));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="modal-backdrop">
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Publier la vidéo">
        <h3>Publier la vidéo</h3>
        {!preview ? <p className="muted">Chargement…</p> : null}
        {preview?.blocker ? <p className="error">{preview.blocker}</p> : null}
        {preview && preview.video ? (
          <div className="publish">
            <video className="final" src={mediaUrl(run, preview.video)} controls preload="metadata" />
            <div className="publish-body">
              <p>
                <strong>{preview.title}</strong>
              </p>
              <h4>Légende complète</h4>
              <pre className="caption">{preview.caption}</pre>
              <h4>Plateformes</h4>
              <ul className="platforms">
                {(preview.platforms ?? []).map((p) => (
                  <li key={p.platform}>
                    <label>
                      <input
                        type="checkbox"
                        disabled={!p.ready}
                        checked={!!chosen[p.platform]}
                        onChange={() => setChosen((c) => ({ ...c, [p.platform]: !c[p.platform] }))}
                      />{" "}
                      {PLATFORM_LABELS[p.platform] ?? p.label}
                    </label>
                    {p.published_url ? (
                      <span className="small">
                        {" "}
                        déjà publiée :{" "}
                        {p.published_url.startsWith("http") ? (
                          <a href={p.published_url} target="_blank" rel="noreferrer">
                            {p.published_url}
                          </a>
                        ) : (
                          p.published_url
                        )}
                      </span>
                    ) : null}
                    {(p.warnings ?? []).map((w) => (
                      <div key={w} className="small warn">
                        {w}
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
              {republish ? (
                <label className="small">
                  <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} /> Republier sur les
                  plateformes où la vidéo est déjà
                </label>
              ) : null}
            </div>
          </div>
        ) : null}
        {error ? <p className="error">{error}</p> : null}
        <div className="actions end">
          <button onClick={onClose}>Annuler</button>
          <button
            className="primary"
            disabled={!preview?.ready || platforms.length === 0 || (republish && !force)}
            onClick={publish}
          >
            Publier maintenant sur {platforms.map((p) => PLATFORM_LABELS[p] ?? p).join(", ") || "…"}
          </button>
        </div>
      </div>
    </div>
  );
}
