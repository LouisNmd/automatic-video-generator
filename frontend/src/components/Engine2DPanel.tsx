import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, json, runFileUrl, type JobView } from "../api/client";
import type { components } from "../api/schema";
import { formatUsd } from "../format";
import { useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import { ImageDrop } from "./Editors";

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

/** « 2, 5 et 9 » (scene numbers, counted from 1). */
export function sceneList(indexes: number[]): string {
  const numbers = indexes.map((n) => n + 1);
  if (numbers.length < 2) return numbers.join("");
  return `${numbers.slice(0, -1).join(", ")} et ${numbers[numbers.length - 1]}`;
}

const STEP = 0.01;
const BIG_STEP = 0.05;
const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** A drawing with its marks: drag a point with the mouse, or select it and use the arrow keys. */
export function MarkBoard({
  layer,
  url,
  onMove,
  only,
}: {
  layer: Layer;
  url: string | null;
  onMove: (name: string, x: number, y: number) => void;
  /** Only this mark is shown (the one the app asks to click). */
  only?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [live, setLive] = useState<Record<string, [number, number]>>({});
  const at = (event: { clientX: number; clientY: number }): [number, number] => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return [0.5, 0.5];
    return [clamp((event.clientX - rect.left) / rect.width), clamp((event.clientY - rect.top) / rect.height)];
  };
  const marks = layer.marks.filter((m) => !only || m.name === only);
  return (
    <div
      ref={box}
      className="mark-board"
      data-testid={`marks-${layer.id}`}
      style={{ position: "relative", display: "inline-block", touchAction: "none" }}
      onClick={(e) => {
        if (!only || (e.target !== e.currentTarget && (e.target as HTMLElement).tagName !== "IMG")) return;
        const [x, y] = at(e);
        onMove(only, x, y);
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
        const [x, y] = live[m.name] ?? [m.x, m.y];
        return (
          <button
            key={m.name}
            type="button"
            className={`mark-dot${m.trusted ? "" : " mark-doubt"}`}
            aria-label={`Repère ${m.label}${m.source === "click" ? " (à la main)" : ""}`}
            data-x={x}
            data-y={y}
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: `${y * 100}%`,
              transform: "translate(-50%, -50%)",
              width: "1rem",
              height: "1rem",
              padding: 0,
              borderRadius: "50%",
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
          />
        );
      })}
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
}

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
}: Props) {
  const base = `/api/runs/${encodeURIComponent(run)}`;
  const url = `${base}/scenes/${index}/engine2d`;
  const number = index + 1;
  const [view, setView] = useState<View | null>(null);
  const [checking, setChecking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const ask = useConfirm();
  const askText = useConfirmText();
  const fail = (e: unknown) => onError((e as Error).message);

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
    (checking || view.to_check.some(([id]) => view.layers.some((l) => l.id === id && l.scenes.includes(index))));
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

  const mark = async (layer: string, name: string, x: number, y: number) => {
    onError(null);
    try {
      await api(`${base}/layers/marks`, json("PUT", { layer, name, x, y }));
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
      const done = await api<Kept>(`${base}/layers/keep`, json("PUT", { layer: layer.id }));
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
      const found = await api<Rechecked>(`${base}/layers/recheck`, json("POST", {}));
      const accepted = found.accepted ?? [];
      const still = Object.keys(found.still_refused ?? {});
      setNote(
        accepted.length
          ? `${accepted.length} dessin${accepted.length > 1 ? "s" : ""} accepté${accepted.length > 1 ? "s" : ""} avec les règles actuelles : ${accepted.join(", ")}. Rien n'a été payé.`
          : "Aucun dessin refusé ne passe avec les règles actuelles. Rien n'a été payé.",
      );
      if (still.length) setNote((n) => `${n ?? ""} Toujours refusés : ${still.join(", ")}.`);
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
    if (layer.reused_in.length) lines.push(`Ce dessin est utilisé par les scènes ${sceneList(layer.scenes)}.`);
    if (layer.partner) lines.push(`Il va avec ${layer.partner} : les deux seront redessinés ensemble.`);
    if (lines.length && !(await askText(`Redessiner ${layer.id} ?`, lines.join(" "), "Continuer"))) return;
    onError(null);
    try {
      const job = await withConfirmation(ask, `Redessiner ${layer.id}`, (confirmed) =>
        api<JobView>(`${base}/layers/redraw`, json("POST", { layers: [layer.id], confirmed })),
      );
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  const draw = async () => {
    onError(null);
    try {
      const job = await withConfirmation(ask, `Dessiner les calques de la scène ${number}`, (confirmed) =>
        api<JobView>(`${base}/layers/draw`, json("POST", { scenes: [index], confirmed })),
      );
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  const preview = async () => {
    onError(null);
    try {
      onJob(await api<JobView>(`${base}/scenes/${index}/preview`, json("POST", {})));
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
      const done = await api<Result>(`${url}/use-composed`, json("POST", { confirmed: true }));
      setView(complete(done.view));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const fileUrl = (layer: Layer) => (layer.file ? runFileUrl(run, layer.file, layer.version ?? undefined) : null);
  const layerById = (id: string) => view.layers.find((l) => l.id === id);
  const pending = view.to_check.filter(([id]) => view.layers.some((l) => l.id === id && l.scenes.includes(index)));
  const next = pending[0];
  const nextLayer = next ? layerById(next[0]) : undefined;
  const mine = view.layers.filter((l) => l.scenes.includes(index));
  const notDrawn = view.mode === "2d" && !view.drawn;
  // Refused drawings are shown right here, not only in the folded list: keeping one is the usual way out (#257).
  const refused = mine.filter((l) => l.status === "refused" && l.file);
  /** The marks open large in place of the image when a host is given (#233), else right here. */
  const inHost = (node: React.ReactNode) => (marksHost ? createPortal(node, marksHost) : node);
  const cost = (n: number, usd: number) => (n ? ` · ${n} dessin${n > 1 ? "s" : ""} à faire (≈ ${formatUsd(usd)})` : "");

  return (
    <section className="board-part engine2d" aria-label={`Moteur 2D de la scène ${number}`}>
      <h4>Moteur 2D {pending.length ? <span className="pill stage-stale">à vérifier</span> : null}</h4>
      <label className="small">
        Mode{" "}
        <select
          aria-label={`Mode de la scène ${number}`}
          value={view.mode}
          disabled={busy}
          onChange={(e) => void change("Changer le mode", { mode: e.target.value })}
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
      {view.mode === "2d" ? (
        <>
          <p className="small">
            <label>
              Plan type{" "}
              <select
                aria-label={`Plan type de la scène ${number}`}
                value={view.recipe ?? ""}
                disabled={busy}
                onChange={(e) => void change("Changer le plan type", { recipe: e.target.value })}
              >
                {view.options.map((o) => (
                  <option key={o.recipe} value={o.recipe} disabled={!o.playable}>
                    {o.label}
                    {o.automatic ? " · choix automatique" : ""}
                    {o.playable ? cost(o.new_drawings, o.usd_high) : ` · impossible : ${o.why_not ?? ""}`}
                  </option>
                ))}
              </select>
            </label>{" "}
            {view.recipe_manual ? (
              <button
                className="small"
                disabled={busy}
                onClick={() => void change("Revenir au choix automatique", { recipe: null })}
              >
                Revenir au choix automatique
              </button>
            ) : null}
          </p>
          <div className="small">
            <span id={`trigger-${index}`}>Mot déclencheur (cliquez sur un mot) :</span>{" "}
            <span role="group" aria-labelledby={`trigger-${index}`}>
              {view.words.map((w) => (
                <button
                  key={w.index}
                  type="button"
                  className="small word"
                  aria-pressed={view.trigger === w.text}
                  disabled={busy}
                  onClick={() => void change("Changer le mot déclencheur", { trigger: w.text })}
                >
                  {w.text}
                </button>
              ))}
            </span>{" "}
            {view.trigger_manual ? (
              <button
                className="small"
                disabled={busy}
                onClick={() => void change("Revenir au choix automatique", { trigger: null })}
              >
                Revenir au mot automatique
              </button>
            ) : null}
          </div>
          {view.still_kept ? (
            <div className="small" role="status">
              <p>
                Image déposée à la main : conservée. La vidéo animera les calques ; pour voir votre image dans la vidéo,
                choisissez le mode « Image fixe ». <span className="muted">({view.still_kept})</span>
              </p>
              <button className="small" disabled={busy} onClick={() => void replaceStill()}>
                Utiliser l'image composée
              </button>
            </div>
          ) : null}
          {notDrawn ? (
            <div className="warn small" role="status">
              <p>
                Les calques de cette scène ne sont pas dessinés : sans eux, l'aperçu et la vidéo montreraient l'image
                fixe.
                {view.missing_drawings === 0
                  ? " Un dessin a été refusé : gardez-le s'il est bon (gratuit), sinon redessinez-le ou déposez votre image ci-dessous."
                  : ""}
              </p>
              {refused.length ? (
                <ul className="layers" aria-label="Dessins refusés">
                  {refused.map((l) => (
                    <li key={l.id} aria-label={`Dessin refusé ${l.id}`}>
                      {fileUrl(l) ? (
                        <a href={fileUrl(l) ?? ""} target="_blank" rel="noreferrer">
                          <img src={fileUrl(l) ?? ""} alt={`Calque refusé ${l.id}`} style={{ maxWidth: "8rem" }} />
                        </a>
                      ) : null}
                      <span className="small">
                        {l.id} : {l.reasons.join(" ; ") || "refusé"}
                      </span>{" "}
                      <button className="small" disabled={busy} onClick={() => void keep(l)}>
                        Garder ce dessin quand même
                      </button>{" "}
                      <button className="small" disabled={busy} onClick={() => void redraw(l)}>
                        Redessiner {l.id}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {refused.length ? (
                <button className="small" disabled={busy} onClick={() => void recheck()}>
                  Revérifier les dessins refusés (gratuit)
                </button>
              ) : null}
              {view.missing_drawings > 0 ? (
                <button className="small primary" disabled={busy} onClick={() => void draw()}>
                  Dessiner les calques ({view.missing_drawings} dessin{view.missing_drawings > 1 ? "s" : ""}, ≈{" "}
                  {formatUsd(view.draw_usd)})
                </button>
              ) : null}
            </div>
          ) : null}
          <div className="actions">
            <button className="small" disabled={busy || notDrawn} onClick={() => void preview()}>
              Prévisualiser la scène {number}
            </button>
            <button className="small" aria-pressed={checking} onClick={() => setChecking(!checking)}>
              Vérifier les repères
            </button>
          </div>
          {next && nextLayer ? (
            <div className="marks-ask" role="group" aria-label="Repère à vérifier">
              <p className="small warn">{next[2].startsWith("Cliquez") ? next[2] : `Cliquez sur ${next[2]}`}</p>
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
            ? mine.map((l) => (
                <div key={l.id} className="marks-check">
                  <p className="small">
                    {l.id}{" "}
                    <button className="small" disabled={busy} onClick={() => void recalc(l.id)}>
                      Recalculer les repères de {l.id}
                    </button>
                  </p>
                  {inHost(
                    <MarkBoard layer={l} url={fileUrl(l)} onMove={(name, x, y) => void mark(l.id, name, x, y)} />,
                  )}
                </div>
              ))
            : null}
          <details>
            <summary className="small">Pourquoi ce plan et dessins de la scène ({mine.length})</summary>
            {view.reason ? <p className="small muted">Pourquoi : {view.reason}</p> : null}
            {mine.some((l) => l.status === "refused") && !(notDrawn && refused.length) ? (
              <p className="small">
                <button className="small" disabled={busy} onClick={() => void recheck()}>
                  Revérifier les dessins refusés (gratuit)
                </button>{" "}
                <span className="muted">
                  Rejoue le contrôle sur les dessins déjà faits ; rien n'est redessiné ni payé.
                </span>
              </p>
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
                    {fileUrl(l) ? (
                      <img src={fileUrl(l) ?? ""} alt={`Calque ${l.id}`} style={{ maxWidth: "6rem" }} />
                    ) : (
                      <span className="thumb-empty">À dessiner</span>
                    )}
                  </ImageDrop>
                  <span className="small">
                    {l.id} · {STATUS_TEXT[l.status] ?? l.status}
                    {l.reasons.length ? ` (${l.reasons.join(" ; ")})` : ""}
                  </span>
                  {l.status === "refused" && l.file ? (
                    <>
                      {" "}
                      <button className="small" disabled={busy} onClick={() => void keep(l)}>
                        Garder ce dessin quand même
                      </button>
                    </>
                  ) : null}
                  {l.reused_in.length ? (
                    <span className="small muted"> Utilisé par les scènes {sceneList(l.scenes)}.</span>
                  ) : null}
                  {l.counted_at != null && l.counted_at !== index ? (
                    <span className="small muted"> Coût compté à la scène {l.counted_at + 1}.</span>
                  ) : null}{" "}
                  <button className="small" disabled={busy} onClick={() => void redraw(l)}>
                    Redessiner {l.id}
                  </button>
                </li>
              ))}
            </ul>
            <details onToggle={(e) => e.currentTarget.open && void loadReport()}>
              <summary className="small">Refus des contrôles dans cette vidéo</summary>
              {report && report.lines === 0 ? <p className="small muted">Aucun refus enregistré.</p> : null}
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
                            · {m.name} de {m.low} à {m.high} (médiane {m.median})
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
