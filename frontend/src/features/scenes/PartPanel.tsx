import type { ReactNode } from "react";
import type { SceneView } from "../../api/client";
import { PART_LABELS, PART_STATUS_TEXT, partState, type Part } from "../../shared/board";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Panel } from "../../ui/Panel";
import { PART_TONES } from "./sceneModel";

/** One part of a scene (image, clip, montage): its state, its settings and the way to reopen it. */
export function PartPanel({
  scene,
  name,
  label,
  busy,
  onReopen,
  children,
}: {
  scene: SceneView;
  name: Part;
  label: string;
  busy: boolean;
  onReopen: (part: Part) => void;
  children?: ReactNode;
}) {
  const number = scene.index + 1;
  const state = partState(scene, name);
  const status = state?.status ?? "locked";
  return (
    <Panel
      className="board-part"
      level={3}
      role="group"
      aria-label={`${PART_LABELS[name]} de la scène ${number}`}
      title={label}
      aside={
        <Badge tone={PART_TONES[status]} className={`stage-${status}`}>
          {PART_STATUS_TEXT[status] ?? status}
        </Badge>
      }
    >
      {status === "stale" && state?.stale_reason ? <p className="warn small">À revalider : {state.stale_reason}</p> : null}
      {status === "failed" && state?.error ? <p className="error small">{state.error}</p> : null}
      {children}
      <div className="actions">
        {status === "validated" ? (
          <Button size="small" disabled={busy} onClick={() => onReopen(name)}>
            Rouvrir {PART_LABELS[name].toLowerCase()} de la scène {number}
          </Button>
        ) : null}
      </div>
    </Panel>
  );
}
