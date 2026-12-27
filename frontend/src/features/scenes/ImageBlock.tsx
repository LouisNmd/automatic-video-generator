import type { CastView, JobView, SceneView } from "../../api/client";
import { changeImageText, sceneImageUrl } from "../../api/images";
import { startRunJob } from "../../api/runs";
import type { Part } from "../../shared/board";
import { ImageDrop } from "../../shared/Editors";
import { ImageVersions } from "../../shared/ImageVersions";
import { formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { TextArea } from "../../ui/TextArea";
import { ArchivePanel } from "./ArchivePanel";
import { PartPanel } from "./PartPanel";
import { ImagePlan } from "./ScenePlan";

interface Props {
  run: string;
  /** Address of the run, for the panels that receive it. */
  base: string;
  scene: SceneView;
  busy: boolean;
  version: string | undefined;
  cast: CastView[];
  draftKey: string;
  drawing: boolean;
  is2d: boolean;
  redrawPrice: number | null;
  imagePrompt: string;
  setImagePrompt: (value: string) => void;
  comparedFrom: number | null;
  setComparedFrom: (versions: number | null) => void;
  /** Archive pictures are offered (setting « archive.enabled »). */
  archiveEnabled: boolean;
  archiveBlockers?: number[];
  onChoose: (index: number) => void;
  notAssembled?: boolean;
  reload: () => void;
  onError: (message: string | null) => void;
  onJob: (job: JobView) => void;
  onReopen: (part: Part) => void;
  patchScript: (patch: Record<string, unknown>) => Promise<void>;
  task: (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => Promise<void>;
}

/** The key frame of a scene: what it shows, a redraw, a file of one's own or an archive picture. */
export function ImageBlock({
  run,
  base,
  scene,
  busy,
  version,
  cast,
  draftKey,
  drawing,
  is2d,
  redrawPrice,
  imagePrompt,
  setImagePrompt,
  comparedFrom,
  setComparedFrom,
  archiveEnabled,
  archiveBlockers,
  onChoose,
  notAssembled,
  reload,
  onError,
  onJob,
  onReopen,
  patchScript,
  task,
}: Props) {
  const i = scene.index;
  const number = i + 1;
  return (
    <PartPanel scene={scene} name="image" label="Image" busy={busy} onReopen={onReopen}>
      <ImagePlan
        base={base}
        scene={scene}
        busy={busy}
        version={version}
        cast={cast}
        onSave={patchScript}
        draftKey={draftKey}
        onSaved={reload}
        onAsk={(title, body) =>
          task(title, (confirmed) =>
            changeImageText(base, i, { ...body, confirmed }),
          )
        }
      />
      <ImageDrop
        url={sceneImageUrl(run, i)}
        disabled={busy}
        onDone={reload}
        label="Remplacer par un fichier…"
      >
        {is2d ? null : (
          <div className="actions">
            <Button busy={drawing} size="small"
              disabled={busy}
              onClick={() => {
                setComparedFrom((scene.versions ?? []).length);
                return task(
                  `${scene.image ? "Redessiner l'image" : "Dessiner l'image clé"} de la scène ${number}`,
                  (confirmed) =>
                    startRunJob(run, { action: "regenerate", step: "visuals", scenes: [i], confirmed }),
                );
              }}
            >
              {scene.image ? "Redessiner l'image" : "Dessiner l'image clé"}
              {redrawPrice ? ` · ≈ ${formatUsd(redrawPrice)}` : ""}
            </Button>
          </div>
        )}
        <ImageVersions
          run={run}
          kind="scene"
          name={String(i)}
          current={scene.image}
          versions={scene.versions ?? []}
          comparedFrom={comparedFrom}
          busy={busy}
          onDone={reload}
          onDismiss={() => setComparedFrom(null)}
          onError={onError}
        />
        <Disclosure title="Prompt complet de l'image" summaryProps={{ "className": "small" }}>
          <label className="small">
            Prompt complet de l'image{" "}
            <TextArea
              value={imagePrompt || scene.image_prompt_default || ""}
              onChange={(e) => setImagePrompt(e.target.value)}
              onBlur={() =>
                imagePrompt !== (scene.image_prompt ?? "") && void patchScript({ image_prompt: imagePrompt })
              }
            />
          </label>
          <div className="actions">
            <Button size="small"
              disabled={busy || !scene.image_prompt}
              onClick={() => patchScript({ image_prompt: "" })}
            >
              Revenir au prompt généré
            </Button>
          </div>
        </Disclosure>
      </ImageDrop>
      <ArchivePanel
        base={base}
        scene={scene}
        busy={busy}
        notAssembled={notAssembled}
        enabled={archiveEnabled}
        blockers={archiveBlockers}
        onOpenScene={onChoose}
        onChanged={reload}
        onJob={onJob}
      />
    </PartPanel>
  );
}
