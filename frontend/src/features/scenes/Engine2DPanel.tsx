import { useCallback, useEffect, useRef, useState } from "react";
import { runFileUrl, type JobView } from "../../api/client";
import {
  applyComposedImage,
  changeEngine2d,
  drawLayers,
  engine2dView,
  keepLayer,
  layerRefusals,
  placeMark,
  recalculateMarks,
  recheckLayers,
  redrawLayers,
  setBeam,
} from "../../api/engine2d";
import { useConfirm, useConfirmText, withConfirmation } from "../../shared/Confirm";
import { formatUsd } from "../../format";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/inputs";
import { BeamBoard, type Placement } from "./BeamBoard";
import { Effects } from "./Effects";
import { complete, nameOf, type Kept, type Layer, type RawView, type Rechecked, type Report, type Result, type View } from "./engine2dModel";
import { LayerDetails } from "./LayerDetails";
import { LayerMarks } from "./LayerMarks";
import { LayerPicker } from "./LayerPicker";
import { MoreActions } from "./MoreActions";
import { PlanSelect } from "./PlanSelect";

const MODES: [string, string][] = [
  ["2d", "Moteur 2D (gratuit)"],
  ["clip", "Clip IA (payant)"],
  ["still", "Image fixe"],
];

interface Props {
  run: string;
  index: number;
  busy: boolean;
  reload: () => void;
  onError: (message: string | null) => void;
  onJob: (job: JobView) => void;
  /** Where the marks open large, in place of the image (#233); inline when absent. */
  marksHost?: HTMLElement | null;
  /** Told when the marks are shown large, so that the panel can hide the image. */
  onMarksOpen?: (open: boolean) => void;
  /** Told the mode of the scene (« 2d », « clip », « still »), once known. */
  onMode?: (mode: string | null) => void;
  /** Status of each drawing being made by the running task (from its events): ``started``, ``done``, ``failed`` (#272). */
  layerStatus?: Record<string, string>;
  /** What the running task is doing, in words (« Dessin des calques… 2 sur 5 »), when the server says (#272). */
  taskText?: string | null;
}



/** The 2D engine of a scene: mode, plan type, effects, marks and drawings. The server computes everything. */
export function Engine2DPanel({
  run,
  index,
  busy,
  reload,
  onError,
  onJob,
  marksHost = null,
  onMarksOpen,
  onMode,
  layerStatus = {},
  taskText = null,
}: Props) {
  
  
  const number = index + 1;
  const [view, setView] = useState<View | null>(null);
  const [checking, setChecking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const ask = useConfirm();
  const askText = useConfirmText();
  const fail = (e: unknown) => onError((e as Error).message);
  const load = useCallback(() => {
    engine2dView<RawView>(run, index).then(
      (raw) => setView(complete(raw)),
      (e: Error) => onError(e.message),
    );
  }, [run, index, onError]);
  useEffect(load, [load]);
  // The end of a task (drawing, preview, recheck…) changes the layers: read the view again, without any click (#269).
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) load();
    wasBusy.current = busy;
  }, [busy, load]);
  const mode = view?.available ? view.mode : null;
  useEffect(() => onMode?.(mode), [mode, onMode]);
  const marksShown =
    !!view?.available &&
    view.mode === "2d" &&
    (checking ||
      view.to_check.some(([id]) =>
        view.layers.some((l) => l.id === id && l.scenes.includes(index)),
      ));
  useEffect(() => {
    onMarksOpen?.(marksShown && marksHost !== null);
    return () => onMarksOpen?.(false);
  }, [marksShown, marksHost, onMarksOpen]);

  if (!view || !view.available) return null;

  const change = async (title: string, body: Record<string, unknown>) => {
    onError(null);
    try {
      const done = await withConfirmation(ask, title, (confirmed) =>
        changeEngine2d<Result>(run, index, { ...body, confirmed }),
      );
      if (!done) return;
      setView(complete(done.view));
      if (done.job) onJob(done.job);
      reload();
    } catch (e) {
      fail(e);
    }
  };

  /** Place the beam of light by hand, or go back to the detection (``null``): free. */
  const beam = async (placement: Placement | null) => {
    onError(null);
    try {
      const done = await setBeam<Result>(run, index, placement);
      setView(complete(done.view));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const mark = async (
    layer: string,
    name: string,
    x: number,
    y: number,
    radius?: number,
  ) => {
    onError(null);
    try {
      await placeMark(run, { layer, name, x, y, radius });
      load();
    } catch (e) {
      fail(e);
    }
  };

  const recalc = async (layer: string) => {
    try {
      await recalculateMarks(run, layer);
      load();
    } catch (e) {
      fail(e);
    }
  };

  /** Keep a refused drawing as it is: free, no confirmation, the check becomes an opinion (#257). */
  const keep = async (layer: Layer) => {
    onError(null);
    try {
      const done = await keepLayer<Kept>(run, layer.id);
      const warnings = done.warnings ?? [];
      setNote(
        `${nameOf(layer)} : gardé tel quel, gratuitement. Vérifiez-le avec l'aperçu : un dessin refusé peut montrer un défaut.` +
          (warnings.length ? ` ${warnings.join(" ")}` : ""),
      );
      load();
      reload();
    } catch (e) {
      fail(e);
    }
  };

  /** Check the refused drawings again with the current rules: free, nothing is drawn (#257). */
  const recheck = async () => {
    onError(null);
    try {
      const found = await recheckLayers<Rechecked>(run);
      const accepted = found.accepted ?? [];
      const still = Object.keys(found.still_refused ?? {});
      setNote(
        accepted.length
          ? `${accepted.length} dessin${accepted.length > 1 ? "s" : ""} accepté${accepted.length > 1 ? "s" : ""} avec les règles actuelles : ${accepted.join(", ")}. Rien n'a été payé.`
          : "Aucun dessin refusé ne passe avec les règles actuelles. Rien n'a été payé.",
      );
      if (still.length)
        setNote((n) => `${n ?? ""} Toujours refusés : ${still.join(", ")}.`);
      load();
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const loadReport = async () => {
    try {
      setReport(await layerRefusals<Report>(run));
    } catch (e) {
      fail(e);
    }
  };

  const redraw = async (layer: Layer) => {
    onError(null);
    try {
      const job = await withConfirmation(
        ask,
        `Redessiner ${nameOf(layer)}`,
        (confirmed) =>
          redrawLayers(run, { layers: [layer.id], confirmed }),
      );
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  /** « Lancer l'animation 2D »: draw what is missing (paid, confirmed), compose, then render the preview: one task. */
  const launch = async () => {
    onError(null);
    try {
      const job = await withConfirmation(
        ask,
        `Lancer l'animation 2D de la scène ${number}`,
        (confirmed) =>
          drawLayers(run, { scenes: [index], then_preview: true, confirmed }),
      );
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  const replaceStill = async () => {
    const ok = await askText(
      `Utiliser l'image composée pour la scène ${number} ?`,
      "Votre image est mise de côté dans le dossier « _remplacées » de la vidéo (rien n'est supprimé) et remplacée par l'image composée à partir des calques. Gratuit.",
      "Utiliser l'image composée",
    );
    if (!ok) return;
    onError(null);
    try {
      const done = await applyComposedImage<Result>(run, index, { confirmed: true });
      setView(complete(done.view));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const fileUrl = (layer: Layer) =>
    layer.file ? runFileUrl(run, layer.file, layer.version ?? undefined) : null;
  const layerById = (id: string) => view.layers.find((l) => l.id === id);
  const beamLayer = view.beam ? layerById(view.beam.layer) : undefined;
  const beamUrl = beamLayer ? fileUrl(beamLayer) : null;
  const pending = view.to_check.filter(([id]) =>
    view.layers.some((l) => l.id === id && l.scenes.includes(index)),
  );
  const next = pending[0];
  const nextLayer = next ? layerById(next[0]) : undefined;
  const mine = view.layers.filter((l) => l.scenes.includes(index));
  const notDrawn = view.mode === "2d" && !view.drawn;
  const chosen = view.options.find((o) => o.recipe === view.recipe);
  const making = (id: string) => layerStatus[id] === "started";
  const refused = mine.filter((l) => l.status === "refused" && l.file);
  const pickedLayer = mine.find((l) => l.id === pick) ?? refused[0] ?? mine[0];
  const launchLabel =
    view.missing_drawings > 0
      ? `Dessiner les calques et lancer l'animation (≈ ${formatUsd(view.draw_usd)})`
      : view.preview_made
        ? "Relancer l'animation 2D"
        : "Lancer l'animation 2D";
  // Refused drawings are shown right here, not only in the folded list: keeping one is the usual way out (#257).
  const planSelect = (
    <PlanSelect
      number={number}
      recipe={view.recipe}
      options={view.options}
      disabled={busy}
      onChange={(recipe) => void change("Changer le plan type", { recipe })}
    />
  );

  return (
    <section
      className="board-part engine2d"
      aria-label={`Moteur 2D de la scène ${number}`}
    >
      <h4>
        Moteur 2D{" "}
        {pending.length ? (
          <Badge className="stage-stale">à vérifier</Badge>
        ) : null}
      </h4>
      <label className="small">
        Mode{" "}
        <Select
          aria-label={`Mode de la scène ${number}`}
          value={view.mode}
          disabled={busy}
          onChange={(e) =>
            void change("Changer le mode", { mode: e.target.value })
          }
        >
          {MODES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
              {value === view.mode_automatic ? " · choix automatique" : ""}
            </option>
          ))}
        </Select>
      </label>
      {view.notice ? (
        <p className="small" role="status">
          {view.notice}
        </p>
      ) : null}
      {view.mode === "still" && view.recipe_automatic == null ? (
        // An object scene: a still image until a plan is picked, any plan can be (#289).
        <p className="small">{planSelect}</p>
      ) : null}
      {view.mode === "2d" ? (
        <>
          <p className="small">
            {planSelect}
            <span className="small muted" id={`plan-cost-${index}`}>
              {" "}
              {chosen && chosen.new_drawings
                ? `Choisir ce plan ne coûte rien. « Lancer l'animation 2D » dessinera ${chosen.new_drawings} dessin${chosen.new_drawings > 1 ? "s" : ""} (≈ ${formatUsd(chosen.usd_high)}).`
                : "Choisir ce plan ne coûte rien ; aucun nouveau dessin n'est à faire."}
            </span>
          </p>
          {view.effects.length ? (
            <Effects
              number={number}
              effects={view.effects}
              manual={view.effects_manual}
              known={view.effects_known}
              intensity={view.intensity}
              warning={view.effects_warning}
              disabled={busy}
              onChange={(body) => change("Changer les effets", body)}
              onPreview={view.missing_drawings > 0 ? undefined : () => launch()}
            />
          ) : null}
          {beamUrl && view.beam ? (
            <BeamBoard
              key={beamUrl}
              number={number}
              url={beamUrl}
              beam={view.beam}
              disabled={busy}
              onSave={(placement) => beam(placement)}
            />
          ) : null}
          {view.still_kept ? (
            <div className="small" role="status">
              <p>
                Image déposée à la main : conservée. La vidéo animera les
                calques ; pour voir votre image dans la vidéo, choisissez le
                mode « Image fixe ».{" "}
                <span className="muted">({view.still_kept})</span>
              </p>
            </div>
          ) : null}
          {notDrawn ? (
            <div className="warn small" role="status">
              <p>
                Les calques de cette scène ne sont pas dessinés : sans eux,
                l'aperçu et la vidéo montreraient l'image fixe.
                {view.missing_drawings === 0
                  ? " Un dessin a été refusé : gardez-le s'il est bon (gratuit), sinon redessinez-le ou déposez votre image ci-dessous."
                  : ""}
              </p>
            </div>
          ) : null}
          <div className="actions">
            <Button variant="primary" size="small"
              disabled={busy}
              onClick={() => launch()}
            >
              {busy && taskText ? taskText : launchLabel}
            </Button>
            <Button size="small"
              disabled={busy || !pickedLayer}
              onClick={() => (pickedLayer ? redraw(pickedLayer) : undefined)}
            >
              Redessiner l'image
            </Button>
            <MoreActions label={`Plus d'actions de la scène ${number}`}>
              {mine.some((l) => l.status === "refused") ? (
                <Button size="small"
                  disabled={busy}
                  onClick={() => recheck()}
                >
                  Revérifier les dessins refusés (gratuit)
                </Button>
              ) : null}
              <Button size="small"
                aria-pressed={checking}
                onClick={() => setChecking(!checking)}
              >
                Vérifier les repères
              </Button>
              {view.recipe_manual ? (
                <Button size="small"
                  disabled={busy}
                  onClick={() =>
                    change("Revenir au choix automatique", {
                      recipe: null,
                    })
                  }
                >
                  Revenir au choix automatique
                </Button>
              ) : null}
              {view.still_kept ? (
                <Button size="small"
                  disabled={busy}
                  onClick={() => replaceStill()}
                >
                  Utiliser l'image composée
                </Button>
              ) : null}
            </MoreActions>
          </div>
          {busy && taskText ? (
            <p className="small" role="status" aria-live="polite">
              {taskText}
            </p>
          ) : null}
          {mine.length ? (
            <LayerPicker
              index={index}
              layers={mine}
              picked={pickedLayer}
              onPick={setPick}
              busy={busy}
              making={making}
              layerStatus={layerStatus}
              fileUrl={fileUrl}
              onKeep={(layer) => void keep(layer)}
            />
          ) : null}
          <LayerMarks
            layers={mine}
            next={next}
            nextLayer={nextLayer}
            checking={checking}
            busy={busy}
            marksHost={marksHost}
            fileUrl={fileUrl}
            onMark={mark}
            onRecalculate={recalc}
          />
          <LayerDetails
            run={run}
            layers={mine}
            reason={view.reason}
            note={note}
            report={report}
            onOpenReport={() => void loadReport()}
            busy={busy}
            making={making}
            layerStatus={layerStatus}
            fileUrl={fileUrl}
            onReplaced={() => {
              load();
              reload();
            }}
          />
        </>
      ) : (
        <p className="small muted">
          {view.mode === "clip"
            ? "Un clip IA sera créé seulement quand vous lancerez l'animation (payant, avec confirmation)."
            : "La scène reste une image fixe."}{" "}
          Le moteur 2D garde ses dessins : vous pouvez y revenir.
        </p>
      )}
    </section>
  );
}
