import { api, mediaUrl, type Plan } from "../../api/client";
import { ImageDrop, LookEditor } from "../../components/Editors";
import { withConfirmation } from "../../components/Confirm";
import { IMAGE_KINDS } from "./shared";
import type { RunCtx } from "./useRun";

/** « Personnages »: the cast, with the look editor and the redrawing of a reference image. */
export function CastStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!(detail.cast ?? []).length || !r.shows("cast")) return null;

  const redraw = async (castId: string) => {
    r.setActionError(null);
    try {
      const plan = await withConfirmation(r.ask, `Redessiner ${castId}`, (confirmed) =>
        api<Plan>(`${r.base}/images/cast/${encodeURIComponent(castId)}?confirmed=${confirmed}`, { method: "DELETE" }),
      );
      if (plan) {
        r.setSaved({ check: { valid: true, problems: [], duration: null, error: null }, plan });
        r.load();
      }
    } catch (e) {
      r.setActionError((e as Error).message);
    }
  };

  return (
    <section className="card">
      <h3>Personnages</h3>
      <div className="cast">
        {(detail.cast ?? []).map((c) => (
          <figure key={c.id} className="cast-member">
            {c.image ? <img src={mediaUrl(detail.id, c.image)} alt={c.name} /> : <span className="thumb-empty">Pas encore dessiné</span>}
            <figcaption>
              <strong>{c.name}</strong> <code>{c.id}</code>
              {c.real_person ? <span className="pill">personne réelle</span> : null}
              <span className={`badge badge-${c.image_kind}`}>{IMAGE_KINDS[c.image_kind ?? "missing"]}</span>
              <div className="small muted">{c.look}</div>
              {r.editingLook === c.id ? (
                <LookEditor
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
                  <button className="small" disabled={r.busy} onClick={() => r.setEditingLook(c.id)}>
                    Modifier le look
                  </button>
                  <button className="small" disabled={r.busy || !c.image} onClick={() => void redraw(c.id)}>
                    Redessiner
                  </button>
                </div>
              )}
              <ImageDrop
                url={`/api/runs/${encodeURIComponent(detail.id)}/images/cast/${encodeURIComponent(c.id)}`}
                disabled={r.busy}
                onDone={r.load}
                beforeSave={r.guardEdit("cast")}
              >
                {null}
              </ImageDrop>
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}
