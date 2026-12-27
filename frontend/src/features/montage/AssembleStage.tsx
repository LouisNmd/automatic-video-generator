import { Fragment } from "react";
import { Notice } from "../../ui/Notice";
import { mediaUrl } from "../../api/client";
import { AssemblyEffects } from "./AssemblyEffects";
import { AssemblyNotes } from "../../shared/AssemblyNotes";
import { sceneNumber } from "../../format";
import type { RunCtx } from "../../shared/useRun";
import { Badge } from "../../ui/Badge";
import { Button, LinkButton } from "../../ui/Button";

/**
 * « Assemblage » (stage `assemble`): the video on the left, the music and the sound design on the right (#230).
 * Nothing about publication or results is here: that is the next stage. The action (assemble, reassemble, validate)
 * is in the fixed bar; this page only says what it will do.
 */
export function AssembleStage({ r }: { r: RunCtx }) {
  const { detail } = r;
  if (!r.shows("assemble")) return null;
  const made = !!detail.final;
  const openScene = (index: number) =>
    void r.go("keyframes").then(() => r.setFocusScene({ index, seq: Date.now() }));
  return (
    <section className="card assemble-stage">
      <div className="assemble-grid">
        {made && detail.final ? (
          <div className="assemble-video">
            <h3>Vidéo assemblée</h3>
            <video className="final" src={mediaUrl(detail.id, detail.final)} controls preload="metadata" />
          </div>
        ) : null}
        <div className="assemble-settings">
          <h3>Réglages du montage</h3>
          {made && detail.outdated_reason ? (
            <Notice tone="attention" className="small">
              {detail.outdated_reason}
            </Notice>
          ) : null}
          <AssemblyNotes readiness={detail.readiness} onOpenScene={openScene} />
          {detail.archive_uses?.length ? (
            <p className="small">
              Image d'archive :{" "}
              {detail.archive_uses.map((use, k) => (
                <Fragment key={use.scene}>
                  {k ? ", " : null}
                  <LinkButton className="small" onClick={() => openScene(use.scene)}>
                    scène {sceneNumber(use.scene)}
                    {use.times ? ` (${use.times})` : ""}
                  </LinkButton>
                </Fragment>
              ))}
            </p>
          ) : detail.archive_enabled ? (
            <p className="small muted">
              Aucune image d'archive dans cette vidéo.{" "}
              <LinkButton className="small" onClick={() => r.go("keyframes")}>
                Voir les scènes
              </LinkButton>
            </p>
          ) : null}
          {/* Mounted only here: it reads its data again every time the stage is shown. */}
          <AssemblyEffects
            run={detail.id}
            disabled={r.busy}
            notMade={!made}
            onSaved={() => r.load()}
          />
        </div>
      </div>
      {r.boardMode ? (
        <div className="scene-strip" role="group" aria-label="Aller à une scène">
          <p className="small muted">Ouvrir une scène :</p>
          <ul>
            {(detail.scenes ?? []).map((scene) => (
              <li key={scene.index}>
                <Button className="thumb"
                  aria-label={`Ouvrir la scène ${sceneNumber(scene.index)}${scene.archive ? ", image d'archive" : ""}`}
                  onClick={() => openScene(scene.index)}
                >
                  {scene.image ? <img src={mediaUrl(detail.id, scene.image)} alt="" loading="lazy" /> : <span className="thumb-empty" />}
                  <span className="small">{sceneNumber(scene.index)}</span>
                  {scene.archive ? <Badge>Archive</Badge> : null}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
