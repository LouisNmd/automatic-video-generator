import type { RunCtx } from "../../shared/useRun";
import { LinkButton } from "../../ui/Button";

/**
 * « Tout faire d'une traite » on the video page (#528): where the chain is, what it cost and what is left to look at.
 * Every sentence and amount comes from the server.
 */
export function AutoBanner({ r }: { r: RunCtx }) {
  const auto = r.detail.auto;
  if (!auto) return null;
  const review = auto.review ?? [];
  return (
    <section className="card auto-banner" aria-label="Tout faire d'une traite">
      <p>
        <strong>{auto.title}</strong>
      </p>
      <p className={auto.over_budget ? "error" : "small muted"}>{auto.cost}</p>
      {auto.message ? <p className={auto.stop_stage ? "error small" : "small"}>{auto.message}</p> : null}
      {(auto.claims ?? []).map((claim) => (
        <p key={claim} className="small">
          {claim}
        </p>
      ))}
      {auto.stop_stage ? (
        <p>
          <LinkButton className="small" onClick={() => r.openAt(auto.stop_stage!, null)}>
            Aller à « {r.labelOf(auto.stop_stage)} »
          </LinkButton>
        </p>
      ) : null}
      {review.length ? (
        <>
          <p className="small">
            <strong>À revoir</strong>
          </p>
          <ul className="small">
            {review.map((line, i) => (
              <li key={i}>
                <LinkButton className="small" onClick={() => r.openAt(line.stage, line.scene ?? null)}>
                  {line.where}
                </LinkButton>{" "}
                {line.text}
              </li>
            ))}
          </ul>
        </>
      ) : auto.state === "done" ? (
        <p className="small">Rien de particulier à revoir. Regardez la vidéo avant de publier.</p>
      ) : null}
    </section>
  );
}
