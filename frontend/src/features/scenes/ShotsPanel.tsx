import { useEffect, useState } from "react";
import { type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { acceptShots, getShots, keepShot, revertShot, reviewShots } from "../../api/shots";

type View = components["schemas"]["ShotsView"];
type Card = components["schemas"]["ShotCard"];

const several = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;

/** « Idées d'images » (#434): the images read again on a click; a new plan is applied only when accepted. */
export function ShotsPanel({
  run,
  refresh,
  disabled,
  working,
  onJob,
  onSaved,
}: {
  run: string;
  /** Changes when the run does: the block is read again. */
  refresh: unknown;
  disabled?: boolean;
  /** The reading or search started here is running. */
  working?: boolean;
  onJob: (job: JobView) => void;
  onSaved: () => void;
}) {
  const ask = useConfirm();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  

  useEffect(() => {
    getShots<View>(run).then(setView, (e: Error) => setError(e.message));
  }, [run, refresh]);

  const send = async (change: () => Promise<View>) => {
    setError(null);
    try {
      setView(await change());
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const review = async () => {
    setError(null);
    try {
      const job = await withConfirmation(ask, "Relire les images", (confirmed) =>
        reviewShots(run, { confirmed }),
      );
      if (job) onJob(job);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // No price, no block: an answer without it is not a view of this run.
  if (view?.usd_high == null) return error ? <p className="error small">{error}</p> : null;
  const cards = view.scenes ?? [];
  const weak = cards.filter((c) => !c.strong);
  const strong = cards.filter((c) => c.strong);
  const waiting = weak.filter((c) => c.ready);
  const excluded = Object.entries(view.excluded ?? {});

  const card = (c: Card) => (
    <div key={c.index} className="title-pair">
      <p>
        <strong>Scène {c.index + 1}</strong> : « {c.text} »
      </p>
      {c.before_fr ? <p className="small">Avant : {c.before_fr}</p> : null}
      {c.after_fr && !c.refused ? <p className="small">Après : {c.after_fr}</p> : null}
      <p className="small muted">{c.reason}</p>
      {c.refused ? <p className="small muted">Plan gardé : {c.refused}.</p> : null}
      {view.excluded?.[String(c.index + 1)] ? (
        <p className="small muted">Plan gardé : {view.excluded[String(c.index + 1)]}.</p>
      ) : null}
      {c.outdated ? <p className="small muted">La scène a changé depuis : relisez les images.</p> : null}
      {c.status === "kept" ? <p className="small muted">Ancienne image gardée.</p> : null}
      {c.status === "accepted" ? <p className="small">Nouvelle image acceptée.</p> : null}
      {c.ready ? (
        <div className="actions">
          <Button size="small" disabled={disabled} onClick={() => send(() => acceptShots<View>(run, { scenes: [c.index] }))}>
            Accepter
          </Button>
          <Button size="small" disabled={disabled} onClick={() => send(() => keepShot<View>(run, c.index))}>
            Garder l'ancienne
          </Button>
        </div>
      ) : null}
      {c.revertible ? (
        <div className="actions">
          <Button size="small" disabled={disabled} onClick={() => send(() => revertShot<View>(run, c.index))}>
            Revenir à l'ancienne image
          </Button>
        </div>
      ) : null}
    </div>
  );

  return (
    <div className="titles-panel">
      <h4>Idées d'images</h4>
      <p className="small muted">
        Claude relit chaque image face à sa phrase et propose, pour les plus faibles, une idée avec plus d'action. Rien
        n'est appliqué ni redessiné sans votre accord.
      </p>
      <div className="actions">
        <Button busy={working} disabled={disabled} onClick={() => review()}>
          Relire les images ({formatUsd(view.usd_low)} à {formatUsd(view.usd_high)})
        </Button>
        {waiting.length > 1 ? (
          <Button disabled={disabled} onClick={() => send(() => acceptShots<View>(run, {}))}>
            Tout accepter
          </Button>
        ) : null}
      </div>
      {error ? (
        <p className="error small" role="alert">
          {error}
        </p>
      ) : null}
      {cards.length ? (
        <p>
          {weak.length
            ? `${several(weak.length, "image", "images")} à renforcer sur ${view.total}`
            : "Aucune image à renforcer."}
        </p>
      ) : null}
      {view.redraw_count ? (
        <p className="small warn">
          {several(view.redraw_count, "dessin", "dessins")} à refaire (≈ {formatUsd(view.redraw_usd)}). Rien n'est lancé
          ici.
        </p>
      ) : null}
      {weak.map(card)}
      {strong.length ? (
        <Disclosure title={`Images fortes (${strong.length})`}>
          <ul>
            {strong.map((c) => (
              <li key={c.index} className="small">
                Scène {c.index + 1} : {c.reason}
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}
      {cards.length && excluded.length ? (
        <p className="small muted">
          Scènes laissées telles quelles : {excluded.map(([n, why]) => `${n} (${why})`).join(", ")}.
        </p>
      ) : null}
    </div>
  );
}
