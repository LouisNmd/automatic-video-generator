import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, json, runFileUrl, type JobView } from "../api/client";
import type { components } from "../api/schema";
import { formatUsd } from "../format";
import { useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import { Effects } from "./Effects";
import { ImageDrop } from "./Editors";
import { ImageLoading } from "./Loading";

type RawView = components["schemas"]["Engine2DView"];
type RawLayer = components["schemas"]["LayerView"];
type Result = components["schemas"]["EngineResult"];
type Kept = components["schemas"]["KeepResponse"];
type Rechecked = components["schemas"]["RecheckResult"];
type Report = components["schemas"]["RefusalReport"];
type Layer = Required<RawLayer>;
type View = Omit<Required<RawView>, "layers"> & { layers: Layer[] };

/** The server leaves out the lists that are empty: fill them so the screen reads them without checks. */
function complete(raw: RawView): View {
  const layers = (raw.layers ?? []).map(
    (l) =>
      ({
        ...l,
        reasons: l.reasons ?? [],
        scenes: l.scenes ?? [],
        reused_in: l.reused_in ?? [],
        marks: l.marks ?? [],
        to_check: l.to_check ?? [],
      }) as Layer,
  );
  return {
    ...(raw as Required<RawView>),
    options: raw.options ?? [],
    words: raw.words ?? [],
    effects: raw.effects ?? [],
    to_check: raw.to_check ?? [],
    layers,
  };
}

const MODES: [string, string][] = [
  ["2d", "Moteur 2D (gratuit)"],
  ["clip", "Clip IA (payant)"],
  ["still", "Image fixe"],
];

const STATUS_TEXT: Record<string, string> = {
  accepted: "accepté",
  refused: "refusé",
  kept: "refusé par le contrôle, gardé par vous",
  manual: "déposé à la main",
  missing: "à dessiner",
};

/** A drawing's thumbnail; while the task draws it, the old image is dimmed with the pencil and a text (#272). */
function Thumb({
  layer,
  url,
  making,
  waiting,
  width,
}: {
  layer: { id: string };
  url: string | null;
  making: boolean;
  waiting: boolean;
  width: string;
}) {
  if (making) {
    return (
      <span className="thumb-making" aria-busy="true">
        {url ? (
          <img
            className="dimmed"
            src={url}
            alt={`Calque ${layer.id} (en cours de dessin)`}
            style={{ maxWidth: width }}
          />
        ) : null}
        <span className="thumb-pencil" style={{ width }}>
          <ImageLoading />
        </span>
        <span className="small muted" role="status" aria-live="polite">
          Dessin en cours…
        </span>
      </span>
    );
  }
  if (!url)
    return (
      <span className="thumb-empty">
        {waiting ? "En attente" : "À dessiner"}
      </span>
    );
  return (
    <>
      <img src={url} alt={`Calque ${layer.id}`} style={{ maxWidth: width }} />
      {waiting ? <span className="small muted">En attente</span> : null}
    </>
  );
}

/** « Plus d'actions »: the free actions in one menu (a native ``details``: Enter and Space open it, Escape closes it). */
export function MoreActions({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDetailsElement>(null);
  return (
    <details
      ref={ref}
      className="more-actions"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          setOpen(false);
          ref.current?.querySelector("summary")?.focus();
        }
      }}
    >
      <summary className="small" aria-expanded={open} aria-label={label}>
        Plus d'actions
      </summary>
      <div className="actions">{children}</div>
    </details>
  );
}

/** « 2, 5 et 9 » (scene numbers, counted from 1). */
export function sceneList(indexes: number[]): string {
  const numbers = indexes.map((n) => n + 1);
  if (numbers.length < 2) return numbers.join("");
  return `${numbers.slice(0, -1).join(", ")} et ${numbers[numbers.length - 1]}`;
}

/** Zones of a whole picture, one per character (the server accepts no other name). */
const ZONES = ["person_1", "person_2", "person_3", "person_4"];

const STEP = 0.01;
const BIG_STEP = 0.05;
const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** Where the number of a mark goes around its point: another side for each neighbour already close to it (#270). */
const SIDES = ["right", "left", "below", "above"] as const;
const CLOSE = 0.1;

/** The words for the state of a mark: never a colour alone. */
function markState(m: Layer["marks"][number]): string {
  if (m.source === "click") return "placé à la main";
  if (!m.trusted) return `peu fiable (confiance ${Math.round(m.confidence * 100)} %) : à vérifier`;
  return "sûr";
}

/** A drawing with its marks: drag a point with the mouse, or select it and use the arrow keys. */
export function MarkBoard({
  layer,
  url,
  onMove,
  only,
  onAdd,
}: {
  layer: Layer;
  url: string | null;
  onMove: (name: string, x: number, y: number) => void;
  /** A click on the picture itself places something new there (the protected zones, #290). */
  onAdd?: (x: number, y: number) => void;
  /** Only this mark is shown (the one the app asks to click). */
  only?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [live, setLive] = useState<Record<string, [number, number]>>({});
  const at = (event: {
    clientX: number;
    clientY: number;
  }): [number, number] => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return [0.5, 0.5];
    return [
      clamp((event.clientX - rect.left) / rect.width),
      clamp((event.clientY - rect.top) / rect.height),
    ];
  };
  const marks = layer.marks.filter((m) => !only || m.name === only);
  const sides = marks.map((m, i) => {
    const near = marks.slice(0, i).filter((o) => Math.hypot(o.x - m.x, o.y - m.y) < CLOSE).length;
    return SIDES[near % SIDES.length];
  });
  return (
    <div className="mark-figure">
    <div
      ref={box}
      className="mark-board"
      data-testid={`marks-${layer.id}`}
      style={{
        position: "relative",
        display: "inline-block",
        touchAction: "none",
      }}
      onClick={(e) => {
        if (
          e.target !== e.currentTarget &&
          (e.target as HTMLElement).tagName !== "IMG"
        )
          return;
        const [x, y] = at(e);
        if (only) onMove(only, x, y);
        else onAdd?.(x, y);
      }}
      onPointerMove={(e) => drag && setLive((l) => ({ ...l, [drag]: at(e) }))}
      onPointerUp={(e) => {
        if (!drag) return;
        const [x, y] = at(e);
        setLive((l) => ({ ...l, [drag]: [x, y] }));
        onMove(drag, x, y);
        setDrag(null);
      }}
    >
      {url ? (
        <img
          src={url}
          alt={`Dessin ${layer.id}`}
          style={{ maxWidth: "min(100%, 270px)", display: "block" }}
          draggable={false}
        />
      ) : null}
      {marks.map((m) => {
        if (m.radius == null) return null;
        const [x, y] = live[m.name] ?? [m.x, m.y];
        return (
          <span
            key={`zone-${m.name}`}
            data-testid={`zone-${m.name}`}
            aria-hidden="true"
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: `${y * 100}%`,
              height: `${m.radius * 200}%`,
              aspectRatio: "1",
              transform: "translate(-50%, -50%)",
              borderRadius: "50%",
              border: "2px dashed currentColor",
              pointerEvents: "none",
            }}
          />
        );
      })}
      {marks.map((m, i) => {
        const [x, y] = live[m.name] ?? [m.x, m.y];
        return (
          <button
            key={m.name}
            type="button"
            className={`mark-dot${m.trusted ? "" : " mark-doubt"}${m.source === "click" ? " mark-hand" : ""}`}
            aria-label={`Repère ${m.label}${m.source === "click" ? " (à la main)" : ""}`}
            data-x={x}
            data-y={y}
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: `${y * 100}%`,
              transform: "translate(-50%, -50%)",
            }}
            onPointerDown={(e) => {
              e.stopPropagation();
              setDrag(m.name);
            }}
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => {
              const step = e.shiftKey ? BIG_STEP : STEP;
              const delta: Record<string, [number, number]> = {
                ArrowLeft: [-step, 0],
                ArrowRight: [step, 0],
                ArrowUp: [0, -step],
                ArrowDown: [0, step],
              };
              const d = delta[e.key];
              if (!d) return;
              e.preventDefault();
              const nx = clamp(Math.round((x + d[0]) * 1000) / 1000);
              const ny = clamp(Math.round((y + d[1]) * 1000) / 1000);
              setLive((l) => ({ ...l, [m.name]: [nx, ny] }));
              onMove(m.name, nx, ny);
            }}
          >
            <span aria-hidden="true" className={`mark-number mark-${sides[i]}`}>
              {i + 1}
            </span>
          </button>
        );
      })}
    </div>
      {marks.length ? (
        <ol className="mark-legend small" aria-label={`Légende des repères de ${layer.id}`}>
          {marks.map((m) => (
            <li key={m.name}>
              {m.label} : <span className="muted">{markState(m)}</span>
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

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

const SIZES = [
  ["small", "Petit"],
  ["normal", "Normal"],
  ["large", "Grand"],
] as const;

/** The 2D engine of a scene: mode, plan type, trigger word, marks and drawings. The server computes everything. */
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
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const url = `${base}/scenes/${index}/engine2d`;
  const number = index + 1;
  const [view, setView] = useState<View | null>(null);
  const [checking, setChecking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const ask = useConfirm();
  const askText = useConfirmText();
  const fail = (e: unknown) => onError((e as Error).message);
  const [sheet, setSheet] = useState<{ path: string; version: string } | null>(null);
  const compare = () =>
    api<{ image: { path: string; version: string } }>(`${url}/size-sheet`, { method: "POST" }).then(
      (done) => setSheet(done.image),
      (e: Error) => onError(e.message),
    );

  const load = useCallback(() => {
    api<RawView>(url).then(
      (raw) => setView(complete(raw)),
      (e: Error) => onError(e.message),
    );
  }, [url, onError]);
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
        api<Result>(url, json("PUT", { ...body, confirmed })),
      );
      if (!done) return;
      setView(complete(done.view));
      if (done.job) onJob(done.job);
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
      await api(
        `${base}/layers/marks`,
        json("PUT", { layer, name, x, y, radius }),
      );
      load();
    } catch (e) {
      fail(e);
    }
  };

  const recalc = async (layer: string) => {
    try {
      await api(`${base}/layers/marks/recalculate`, json("POST", { layer }));
      load();
    } catch (e) {
      fail(e);
    }
  };

  /** Keep a refused drawing as it is: free, no confirmation, the check becomes an opinion (#257). */
  const keep = async (layer: Layer) => {
    onError(null);
    try {
      const done = await api<Kept>(
        `${base}/layers/keep`,
        json("PUT", { layer: layer.id }),
      );
      const warnings = done.warnings ?? [];
      setNote(
        `${layer.id} : gardé tel quel, gratuitement. Vérifiez-le avec l'aperçu : un dessin refusé peut montrer un défaut.` +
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
      const found = await api<Rechecked>(
        `${base}/layers/recheck`,
        json("POST", {}),
      );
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
      setReport(await api<Report>(`${base}/layers/refusals`));
    } catch (e) {
      fail(e);
    }
  };

  const redraw = async (layer: Layer) => {
    const lines: string[] = [];
    if (layer.reused_in.length)
      lines.push(
        `Ce dessin est utilisé par les scènes ${sceneList(layer.scenes)}.`,
      );
    if (
      lines.length &&
      !(await askText(`Redessiner ${layer.id} ?`, lines.join(" "), "Continuer"))
    )
      return;
    onError(null);
    try {
      const job = await withConfirmation(
        ask,
        `Redessiner ${layer.id}`,
        (confirmed) =>
          api<JobView>(
            `${base}/layers/redraw`,
            json("POST", { layers: [layer.id], confirmed }),
          ),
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
          api<JobView>(
            `${base}/layers/draw`,
            json("POST", { scenes: [index], then_preview: true, confirmed }),
          ),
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
      const done = await api<Result>(
        `${url}/use-composed`,
        json("POST", { confirmed: true }),
      );
      setView(complete(done.view));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const fileUrl = (layer: Layer) =>
    layer.file ? runFileUrl(run, layer.file, layer.version ?? undefined) : null;
  const layerById = (id: string) => view.layers.find((l) => l.id === id);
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
  /** The marks open large in place of the image when a host is given (#233), else right here. */
  const inHost = (node: React.ReactNode) =>
    marksHost ? createPortal(node, marksHost) : node;
  const cost = (n: number, usd: number) =>
    n ? ` · ${n} dessin${n > 1 ? "s" : ""} à faire (≈ ${formatUsd(usd)})` : "";

  const planSelect = (
    <label>
      Plan type{" "}
      <select
        aria-label={`Plan type de la scène ${number}`}
        value={view.recipe ?? ""}
        disabled={busy}
        onChange={(e) =>
          void change("Changer le plan type", { recipe: e.target.value })
        }
      >
        {view.recipe ? null : (
          <option value="" disabled>
            Choisir un plan…
          </option>
        )}
        {view.options.map((o) => (
          <option key={o.recipe} value={o.recipe} disabled={!o.playable}>
            {o.label}
            {o.automatic ? " · choix automatique" : ""}
            {o.playable
              ? `${cost(o.new_drawings, o.usd_high)}${o.why_not ? ` · ${o.why_not}` : ""}`
              : ` · impossible : ${o.why_not ?? ""}`}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <section
      className="board-part engine2d"
      aria-label={`Moteur 2D de la scène ${number}`}
    >
      <h4>
        Moteur 2D{" "}
        {pending.length ? (
          <span className="pill stage-stale">à vérifier</span>
        ) : null}
      </h4>
      <label className="small">
        Mode{" "}
        <select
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
        </select>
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
              onChange={(body) => void change("Changer les effets", body)}
              onPreview={view.missing_drawings > 0 ? undefined : () => void launch()}
            />
          ) : null}
          <div className="small">
            <span id={`trigger-${index}`}>
              Mot déclencheur (cliquez sur un mot) :
            </span>{" "}
            <span role="group" aria-labelledby={`trigger-${index}`}>
              {view.words.map((w) => (
                <button
                  key={w.index}
                  type="button"
                  className="small word"
                  aria-pressed={view.trigger === w.text}
                  disabled={busy}
                  onClick={() =>
                    void change("Changer le mot déclencheur", {
                      trigger: w.text,
                    })
                  }
                >
                  {w.text}
                </button>
              ))}
            </span>{" "}
            {view.trigger_manual ? (
              <button
                className="small"
                disabled={busy}
                onClick={() =>
                  void change("Revenir au choix automatique", { trigger: null })
                }
              >
                Revenir au mot automatique
              </button>
            ) : null}
          </div>
          {view.size_percent != null ? (
            <fieldset className="small size-choice" disabled={busy}>
              <legend>Taille du personnage</legend>
              {SIZES.map(([value, label]) => (
                <label key={value} className="check">
                  <input
                    type="radio"
                    name={`size-${index}`}
                    checked={view.size === value}
                    onChange={() => void change("Changer la taille du personnage", { size: value })}
                  />
                  {label}
                </label>
              ))}
              <p>Le personnage fait {view.size_percent} % de la hauteur de l'image.</p>
              <button type="button" className="small" onClick={() => void compare()}>
                Comparer les tailles
              </button>
              {sheet ? (
                <img
                  className="size-sheet"
                  alt={`Tailles du personnage, scène ${number}`}
                  src={runFileUrl(run, sheet.path, sheet.version)}
                />
              ) : null}
            </fieldset>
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
            <button
              className="small primary"
              disabled={busy}
              onClick={() => void launch()}
            >
              {busy && taskText ? taskText : launchLabel}
            </button>
            <button
              className="small"
              disabled={busy || !pickedLayer}
              onClick={() => pickedLayer && void redraw(pickedLayer)}
            >
              Redessiner l'image
            </button>
            <MoreActions label={`Plus d'actions de la scène ${number}`}>
              {mine.some((l) => l.status === "refused") ? (
                <button
                  className="small"
                  disabled={busy}
                  onClick={() => void recheck()}
                >
                  Revérifier les dessins refusés (gratuit)
                </button>
              ) : null}
              <button
                className="small"
                aria-pressed={checking}
                onClick={() => setChecking(!checking)}
              >
                Vérifier les repères
              </button>
              {view.recipe_manual ? (
                <button
                  className="small"
                  disabled={busy}
                  onClick={() =>
                    void change("Revenir au choix automatique", {
                      recipe: null,
                    })
                  }
                >
                  Revenir au choix automatique
                </button>
              ) : null}
              {view.still_kept ? (
                <button
                  className="small"
                  disabled={busy}
                  onClick={() => void replaceStill()}
                >
                  Utiliser l'image composée
                </button>
              ) : null}
            </MoreActions>
          </div>
          {busy && taskText ? (
            <p className="small" role="status" aria-live="polite">
              {taskText}
            </p>
          ) : null}
          {mine.length ? (
            <fieldset
              className="small pick-layer"
              aria-busy={mine.some((l) => making(l.id))}
            >
              <legend>Dessin à redessiner</legend>
              {mine.map((l) => (
                <div key={l.id} className="pick">
                  <label>
                    <input
                      type="radio"
                      name={`pick-${index}`}
                      checked={pickedLayer?.id === l.id}
                      disabled={busy}
                      onChange={() => setPick(l.id)}
                    />{" "}
                    <Thumb
                      layer={l}
                      url={fileUrl(l)}
                      making={making(l.id)}
                      waiting={layerStatus[l.id] === "waiting"}
                      width="4rem"
                    />{" "}
                    {l.id}
                  </label>
                  {l.status === "refused" && l.file ? (
                    <span className="small">
                      {" "}
                      {l.reasons.join(" ; ") || "refusé"}{" "}
                      <button
                        type="button"
                        className="small"
                        disabled={busy}
                        onClick={() => void keep(l)}
                      >
                        Garder ce dessin quand même
                      </button>
                    </span>
                  ) : null}
                </div>
              ))}
            </fieldset>
          ) : null}
          {mine
            .filter((l) => l.kind === "scene" && l.file)
            .map((l) => {
              const free = ZONES.find(
                (name) => !l.marks.some((m) => m.name === name),
              );
              return (
                <div
                  key={l.id}
                  className="small"
                  role="group"
                  aria-label="Zones protégées"
                >
                  <p>
                    Protéger les personnages : cliquez sur chacun dans le
                    dessin. Rien ne bouge à l'intérieur d'un cercle.
                  </p>
                  {inHost(
                    <MarkBoard
                      layer={l}
                      url={fileUrl(l)}
                      onMove={(name, x, y) => void mark(l.id, name, x, y)}
                      onAdd={(x, y) =>
                        free && !busy && void mark(l.id, free, x, y)
                      }
                    />,
                  )}
                  {l.marks.map((m) => (
                    <label key={m.name}>
                      Taille de la zone : {m.label}{" "}
                      <input
                        type="range"
                        min={0.03}
                        max={0.5}
                        step={0.01}
                        defaultValue={m.radius ?? 0.15}
                        disabled={busy}
                        onPointerUp={(e) =>
                          void mark(
                            l.id,
                            m.name,
                            m.x,
                            m.y,
                            Number(e.currentTarget.value),
                          )
                        }
                        onKeyUp={(e) =>
                          void mark(
                            l.id,
                            m.name,
                            m.x,
                            m.y,
                            Number(e.currentTarget.value),
                          )
                        }
                      />
                    </label>
                  ))}
                  {l.marks.length ? (
                    <button
                      type="button"
                      className="small"
                      disabled={busy}
                      onClick={() => void recalc(l.id)}
                    >
                      Retirer les zones protégées
                    </button>
                  ) : null}
                </div>
              );
            })}
          {next && nextLayer ? (
            <div
              className="marks-ask"
              role="group"
              aria-label="Repère à vérifier"
            >
              <p className="small warn">
                {next[2].startsWith("Cliquez")
                  ? next[2]
                  : `Cliquez sur ${next[2]}`}
              </p>
              {inHost(
                <MarkBoard
                  layer={nextLayer}
                  url={fileUrl(nextLayer)}
                  only={next[1]}
                  onMove={(name, x, y) => void mark(nextLayer.id, name, x, y)}
                />,
              )}
            </div>
          ) : null}
          {checking
            ? mine
                .filter((l) => l.kind !== "scene")
                .map((l) => (
                  <div key={l.id} className="marks-check">
                    <p className="small">
                      {l.id}{" "}
                      <button
                        className="small"
                        disabled={busy}
                        onClick={() => void recalc(l.id)}
                      >
                        Recalculer les repères de {l.id}
                      </button>
                    </p>
                    {inHost(
                      <MarkBoard
                        layer={l}
                        url={fileUrl(l)}
                        onMove={(name, x, y) => void mark(l.id, name, x, y)}
                      />,
                    )}
                  </div>
                ))
            : null}
          <details>
            <summary className="small">
              Pourquoi ce plan et dessins de la scène ({mine.length})
            </summary>
            {view.reason ? (
              <p className="small muted">Pourquoi : {view.reason}</p>
            ) : null}
            {note ? (
              <p className="small" role="status">
                {note}
              </p>
            ) : null}
            <ul className="layers">
              {mine.map((l) => (
                <li key={l.id} aria-label={`Dessin ${l.id}`}>
                  <ImageDrop
                    url={`${base}/layers/image?layer=${encodeURIComponent(l.id)}`}
                    disabled={busy}
                    onDone={() => {
                      load();
                      reload();
                    }}
                  >
                    <Thumb
                      layer={l}
                      url={fileUrl(l)}
                      making={making(l.id)}
                      waiting={layerStatus[l.id] === "waiting"}
                      width="6rem"
                    />
                  </ImageDrop>
                  <span className="small">
                    {l.id} · {STATUS_TEXT[l.status] ?? l.status}
                    {l.reasons.length ? ` (${l.reasons.join(" ; ")})` : ""}
                  </span>
                  {l.reused_in.length ? (
                    <span className="small muted">
                      {" "}
                      Utilisé par les scènes {sceneList(l.scenes)}.
                    </span>
                  ) : null}
                  {l.counted_at != null && l.counted_at !== index ? (
                    <span className="small muted">
                      {" "}
                      Coût compté à la scène {l.counted_at + 1}.
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
            <details
              onToggle={(e) => e.currentTarget.open && void loadReport()}
            >
              <summary className="small">
                Refus des contrôles dans cette vidéo
              </summary>
              {report && report.lines === 0 ? (
                <p className="small muted">Aucun refus enregistré.</p>
              ) : null}
              {(report?.kinds ?? []).map((k) => (
                <div key={k.kind} className="small">
                  <strong>
                    {k.kind} ({k.drawings} dessin{k.drawings > 1 ? "s" : ""})
                  </strong>
                  <ul>
                    {(k.codes ?? []).map((c) => (
                      <li key={c.code}>
                        {c.code} : {c.count} fois ({c.french})
                        {(c.measures ?? []).map((m) => (
                          <span key={m.name} className="muted">
                            {" "}
                            · {m.name} de {m.low} à {m.high} (médiane {m.median}
                            )
                          </span>
                        ))}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </details>
          </details>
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
