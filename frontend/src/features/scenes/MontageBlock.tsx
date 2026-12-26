import type { ReactNode } from "react";
import type { AmbienceView, JobView, SceneView } from "../../api/client";
import type { Part } from "../../shared/board";
import { Button } from "../../ui/Button";
import { AmbienceBlock } from "./AmbienceBlock";
import { PartPanel } from "./PartPanel";

interface Props {
  run: string;
  scene: SceneView;
  busy: boolean;
  ambience: AmbienceView | null;
  onAmbience: (view: AmbienceView) => void;
  preview: () => Promise<void>;
  onError: (message: string | null) => void;
  onReopen: (part: Part) => void;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
  /** The sheet of the scene in the diagram (#516). */
  diagram?: ReactNode;
}

/** How a scene is edited into the video: its sheet in the diagram and its sound. */
export function MontageBlock({
  run,
  scene,
  busy,
  ambience,
  onAmbience,
  preview,
  onError,
  onReopen,
  task,
  diagram,
}: Props) {
  const i = scene.index;
  const number = i + 1;
  return (
    <PartPanel scene={scene} name="montage" label="Montage" busy={busy} onReopen={onReopen}>
      {diagram}
      <AmbienceBlock
        run={run}
        scene={i}
        view={ambience}
        busy={busy}
        task={task}
        onChanged={onAmbience}
        onError={onError}
      />
      <div className="actions">
        <Button size="small" disabled={busy} onClick={() => preview()}>
          Aperçu de la scène {number}
        </Button>
      </div>
    </PartPanel>
  );
}
