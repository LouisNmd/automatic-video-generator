import { mediaUrl } from "../../api/client";
import { ImageDrop, LookEditor } from "../../shared/Editors";
import { SentText } from "../../shared/FrenchField";
import { ImageVersions } from "../../shared/ImageVersions";
import { withConfirmation } from "../../shared/Confirm";
import { ImageLoading } from "../../shared/Loading";
import { IMAGE_KINDS } from "../../shared/runActions";
import type { RunCtx } from "../../shared/useRun";
import { Button } from "../../ui/Button";
import { Badge } from "../../ui/Badge";
import { castImageUrl, redrawCast } from "../../api/images";

/** « Personnages »: the cast, with the look editor and the redrawing of a reference image. */
export function CastStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!(detail.cast ?? []).length || !r.shows("cast")) return null;
  // Cast ids drawn right now (« scene » events of the step `visuals` carry the character id).
  const drawing = r.working("visuals") ? Object.entries(r.jobInfo?.scenes["visuals"] ?? {}).filter(([, status]) => status === "started").map(([id]) => id) : [];

  // A paid task that draws the character again; the stage then follows it (loading shown on the character).
  const redraw = async (castId: string) => {
    r.setActionError(null);
    try {
      const job = await withConfirmation(r.ask, `Redessiner ${castId}`, (confirmed) =>
        redrawCast(r.id, castId, { confirmed }),
      );
      if (job) {
        r.followJob(job);
        r.load();
      }
    } catch (e) {
      r.setActionError((e as Error).message);
    }
  };

  return (
    <section className="card loading-zone" aria-busy={drawing.length > 0}>
      <h3>Personnages</h3>
      <div className="cast">
        {(detail.cast ?? []).map((c) => (
          <figure key={c.id} className="cast-member">
            {drawing.includes(c.id) ? (
              <>
                {/* A redrawing keeps the old image, dimmed, until the new one arrives. */}
                {c.image ? <img className="cast-frame dimmed" src={mediaUrl(detail.id, c.image)} alt={`${c.name} (en cours de redessin)`} /> : null}
                {c.image ? null : <ImageLoading label="Dessin en cours" />}
                {c.image ? <span className="small muted">Redessin en cours…</span> : null}
              </>
            ) : c.image ? (
              <img className="cast-frame" src={mediaUrl(detail.id, c.image)} alt={c.name} />
            ) : (
              <span className="cast-frame thumb-empty">Pas encore dessiné</span>
            )}
            <figcaption>
              <strong>{c.name}</strong> <code>{c.id}</code>
              {c.real_person ? <Badge>personne réelle</Badge> : null}
              <Badge tone={c.image_kind === "missing" ? "error" : c.image_kind === "manual" ? "attention" : "neutral"} className={`badge-${c.image_kind}`}>
                {IMAGE_KINDS[c.image_kind ?? "missing"]}
              </Badge>
              <div className="small muted">{c.look_fr ?? c.look}</div>
              <SentText
                english={c.look ?? ""}
                french={c.look_fr}
                run={detail.id}
                fieldRef={`look:${c.id}`}
                onTranslated={() => r.load()}
              />
              {r.editingLook === c.id ? (
                <LookEditor
                  key={c.look_fr ?? c.look}
                  run={detail.id}
                  value={c}
                  disabled={r.busy}
                  beforeSave={r.guardEdit("cast")}
                  onCancel={() => r.setEditingLook(null)}
                  onSaved={(result) => {
                    r.setEditingLook(null);
                    r.onSaved(result);
                  }}
                />
              ) : (
                <div className="actions">
                  <Button size="small" disabled={r.busy} onClick={() => r.setEditingLook(c.id)}>
                    Modifier le look
                  </Button>
                  <Button size="small" busy={r.jobInfo?.scenes["visuals"]?.[c.id] === "started"} disabled={r.busy || !c.image} onClick={() => redraw(c.id)}>
                    Redessiner
                  </Button>
                </div>
              )}
              <ImageDrop
                url={castImageUrl(detail.id, c.id)}
                disabled={r.busy}
                onDone={r.load}
                beforeSave={r.guardEdit("cast")}
              >
                {null}
              </ImageDrop>
              <ImageVersions
                run={detail.id}
                kind="cast"
                name={c.id}
                current={c.image}
                versions={c.versions ?? []}
                comparedFrom={null}
                busy={r.busy}
                onDone={r.load}
                onDismiss={() => undefined}
                onError={r.setActionError}
              />
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}
