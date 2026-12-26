import type { ReactNode } from "react";
import type { AmbienceView, JobView, SceneView } from "../../api/client";
import type { Part } from "../../shared/board";
import { CAMERA_LABELS } from "../../labels";
import { ModelsOffer } from "../../shared/ParallaxModels";
import { Button } from "../../ui/Button";
import { Checkbox, Select } from "../../ui/inputs";
import { AmbienceBlock } from "./AmbienceBlock";
import { PartPanel } from "./PartPanel";
import { DEPTHS, MOVES, type Assembly } from "./sceneModel";

interface Props {
  run: string;
  scene: SceneView;
  busy: boolean;
  is2d: boolean;
  assembly: Assembly | null;
  ambience: AmbienceView | null;
  onAmbience: (view: AmbienceView) => void;
  saveAssembly: (body: Record<string, unknown>) => Promise<void>;
  preview: () => Promise<void>;
  reload: () => void;
  onError: (message: string | null) => void;
  onReopen: (part: Part) => void;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
  /** « Schéma animé » (#516): the block that replaces camera, depth, flash and transition. */
  diagram?: ReactNode;
}

/** How a scene is edited into the video: camera, depth, flash, transition and sound. */
export function MontageBlock({
  run,
  scene,
  busy,
  is2d,
  assembly,
  ambience,
  onAmbience,
  saveAssembly,
  preview,
  reload,
  onError,
  onReopen,
  task,
  diagram,
}: Props) {
  const i = scene.index;
  const number = i + 1;
  const toggleIn = (list: number[], on: boolean) =>
    (on ? [...new Set([...list, i])] : list.filter((n) => n !== i)).sort((a, b) => a - b);
  const cameraChoice = assembly?.camera_moves?.[String(i)] ?? "auto";
  const effective = assembly?.camera_effective?.[i];
  return (
    <PartPanel scene={scene} name="montage" label="Montage" busy={busy} onReopen={onReopen}>
      {diagram ?? (
        <>
      <label className="small">
        Caméra{" "}
        <Select
          aria-label={`Caméra de la scène ${number}`}
          value={cameraChoice}
          disabled={busy || !assembly}
          onChange={(e) => {
            const next = { ...(assembly?.camera_moves ?? {}) };
            if (e.target.value === "auto") delete next[String(i)];
            else next[String(i)] = e.target.value;
            void saveAssembly({ camera_moves: next });
          }}
        >
          {MOVES.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </Select>
      </label>
      {effective ? (
        <span className="small muted"> Mouvement : {CAMERA_LABELS[effective] ?? effective}</span>
      ) : null}
      {is2d ? (
        <>
          {" "}
          <label className="small">
            Profondeur{" "}
            <Select
              aria-label={`Profondeur de la scène ${number}`}
              value={assembly?.depth_choices?.[String(i)] ?? "auto"}
              disabled={busy || !assembly || effective === "none"}
              onChange={(e) => {
                const next = { ...(assembly?.depth_choices ?? {}) };
                if (e.target.value === "auto") delete next[String(i)];
                else next[String(i)] = e.target.value;
                void saveAssembly({ depth_choices: next });
              }}
            >
              <option value="auto">
                Automatique ({(DEPTHS[assembly?.depth_default ?? "soft"] ?? "douce").toLowerCase()})
              </option>
              {Object.entries(DEPTHS).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </Select>
          </label>
          {assembly?.depth_available === false ? (
            <ModelsOffer
              offer={(assembly.depth_choices?.[String(i)] ?? assembly.depth_default) !== "flat" && effective !== "none"}
              onReady={reload}
            />
          ) : null}
        </>
      ) : null}
      <div className="actions">
        <label className="small">
          <Checkbox
            checked={(assembly?.flash_scenes ?? []).includes(i)}
            disabled={busy || !assembly}
            onChange={(e) =>
              void saveAssembly({ flash_scenes: toggleIn(assembly?.flash_scenes ?? [], e.target.checked) })
            }
          />{" "}
          Flash blanc
        </label>
        {i > 0 ? (
          <label className="small">
            <Checkbox
              checked={(assembly?.transition_scenes ?? []).includes(i)}
              disabled={busy || !assembly}
              onChange={(e) =>
                void saveAssembly({
                  transition_scenes: toggleIn(assembly?.transition_scenes ?? [], e.target.checked),
                })
              }
            />{" "}
            Transition glissée
          </label>
        ) : null}
        {i > 0 && assembly?.transition_suggestions?.includes(i) && !assembly.transition_scenes?.length ? (
          <Button size="small"
            disabled={busy}
            onClick={() => saveAssembly({ transition_scenes: assembly.transition_suggestions })}
          >
            Transitions aux changements de partie
          </Button>
        ) : null}
      </div>
        </>
      )}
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
