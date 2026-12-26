import type { DiagramView } from "../../api/diagram";
import { useCallback, useEffect, useRef, useState } from "react";
import type { AmbienceView, ClipModelView, CostsReport, JobView, LayersSummary, RunDetail } from "../../api/client";
import type { SceneView } from "../../api/client";
import { costsReport } from "../../api/costs";
import { setClipSelection } from "../../api/runs";
import { getAmbience, getAssembly, layersSummary } from "../../api/scenes";
import { isDone } from "../../shared/board";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { PreviewPlayer } from "../../shared/PreviewPlayer";
import { Button, LinkButton } from "../../ui/Button";
import { BoardHeader } from "./BoardHeader";
import { ContactSheet } from "./ContactSheet";
import { FilmTile } from "./FilmTile";
import { ScenePanel } from "./ScenePanel";
import { sceneStatus, type Assembly } from "./sceneModel";
import { useSceneKeys } from "./useSceneKeys";

interface BoardProps {
  /** The animation Claude proposed for a scene: put in its draft, saved only by the user. */
  proposal?: { scene: number; motion: string; seq: number } | null;
  onRewrite?: (scene: number, hint: string) => void;
  detail: RunDetail;
  busy: boolean;
  models: ClipModelView[];
  /** A task was started (the page follows it). */
  onJob: (job: JobView) => void;
  reload: () => void;
  onError: (message: string | null) => void;
  /** The catalogue is read again (after the default model changed). */
  onModels: () => void;
  /** Scenes whose key frame is being drawn right now (from the task's events): their image area shows it (#229). */
  drawing?: number[];
  /** True while a drawing task runs: scenes without an image that are not being drawn yet are waiting (#233). */
  drawingActive?: boolean;
  /** Status of each drawing of the running task, by drawing id, and what it is doing in words (#272). */
  layerStatus?: Record<string, string>;
  taskText?: string | null;
  /** The scene shown (0-based), or null for the first one to validate; the page keeps it in the address. */
  selected?: number | null;
  onSelect?: (index: number) => void;
  /** ⌘ Entrée: assembles the video (#481); the bar's main button does the same. */
  onValidate?: (index: number) => void;
  /** The contact sheet (all the images at once) is shown instead of one scene (#235); the page keeps it for the bar. */
  sheet?: boolean;
  onSheet?: (on: boolean) => void;
  /** The sheets of a « schéma animé » video (#516). */
  diagram?: DiagramView | null;
  onDiagram?: (view: DiagramView) => void;
}

/**
 * The scenes, one at a time (#233): a strip of thumbnails with the state of each scene, then the scene chosen with its
 * image, its text and its three blocks (movement, image, montage). The engine decides every state; the strip and the
 * panel only show them.
 */
export function SceneBoard({
  detail,
  busy,
  models,
  onJob,
  reload,
  onError,
  onModels,
  drawing = [],
  drawingActive = false,
  layerStatus = {},
  taskText = null,
  selected = null,
  onSelect,
  onValidate,
  sheet = false,
  onSheet,
  proposal,
  onRewrite,
  diagram,
  onDiagram,
}: BoardProps) {
  const run = detail.id;
  const scenes = detail.scenes ?? [];
  const ask = useConfirm();
  const [assembly, setAssembly] = useState<Assembly | null>(null);
  const [month, setMonth] = useState<CostsReport | null>(null);
  const [layers, setLayers] = useState<LayersSummary | null>(null);
  const [ambience, setAmbience] = useState<AmbienceView | null>(null);

  const loadAssembly = useCallback(
    () =>
      getAssembly<Assembly>(run).then(
        (a) => setAssembly(a),
        () => setAssembly(null),
      ),
    [run],
  );
  useEffect(() => {
    void loadAssembly();
  }, [loadAssembly, detail.version]);
  useEffect(() => {
    layersSummary(run).then(
      (l) => setLayers(l),
      () => setLayers(null),
    );
  }, [run, detail.version]);
  useEffect(() => {
    getAmbience(run).then(
      (a) => setAmbience(a),
      () => setAmbience(null),
    );
  }, [run, detail.version]);
  useEffect(() => {
    costsReport().then(
      (c) => setMonth(c),
      () => setMonth(null),
    );
  }, [detail.version]);

  const waiting = scenes.filter((s) => !isDone(s));
  const known = selected !== null && scenes.some((s) => s.index === selected);
  // The next scene to validate: one with a part to validate, to revalidate or failed, else the first not done.
  const toValidate = waiting.filter((s) => ["to_validate", "stale", "failed"].includes(sceneStatus(s)));
  const nextWaiting = toValidate[0] ?? waiting[0];
  const shownIndex = known ? selected : (nextWaiting?.index ?? scenes[0]?.index ?? 0);
  // Opening on the first scene to validate pins it (and the address), so that validating it does not jump by itself.
  useEffect(() => {
    if (!known && scenes.length > 0) onSelect?.(shownIndex);
  }, [known, scenes.length, shownIndex, onSelect]);
  const choose = (index: number) => onSelect?.(index);

  const fail = (e: unknown) => onError((e as Error).message);
  const task = async (title: string, send: (confirmed: boolean) => Promise<JobView>, warning?: string) => {
    onError(null);
    try {
      const job = await withConfirmation(ask, title, send, warning);
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  /** Saves which scenes are animated (null = every scene); a scene whose clip is running stays selected. */
  const selectScenes = async (list: number[] | null) => {
    onError(null);
    const running = scenes.filter((s) => s.clip?.status === "pending").map((s) => s.index);
    const body = list === null ? null : [...new Set([...list, ...running])].sort((a, b) => a - b);
    try {
      await setClipSelection(run, body);
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const selectOne = async (index: number, checked: boolean) => {
    onError(null);
    const chosen = new Set(scenes.filter((s) => s.selected).map((s) => s.index));
    if (checked) chosen.add(index);
    else chosen.delete(index);
    try {
      await setClipSelection(run, chosen.size === scenes.length ? null : [...chosen].sort((a, b) => a - b));
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const alertsOf = (index: number) => (detail.quality ?? []).filter((a) => a.scene === index);
  const scene = scenes.find((s) => s.index === shownIndex);
  const position = scenes.findIndex((s) => s.index === shownIndex);
  useSceneKeys({ scenes, scene, position, sheet, choose, onValidate });

  // The thumbnail of the scene shown stays visible when the strip scrolls (narrow window).
  const strip = useRef<HTMLOListElement>(null);
  useEffect(() => {
    strip.current?.querySelector('[aria-current="true"]')?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [shownIndex]);

  const tile = (s: SceneView, large: boolean) => (
    <FilmTile
      run={run}
      scene={s}
      large={large}
      drawing={drawing.includes(s.index)}
      waiting={drawingActive && !drawing.includes(s.index) && !s.image}
      alerts={alertsOf(s.index).length}
      current={s.index === shownIndex}
      onOpen={() => {
        choose(s.index);
        if (large) onSheet?.(false);
      }}
    />
  );

  // The contact sheet (#235): the same states as the strip, filtered by state or by character.
  // The rhythm preview (#236): the whole video, or the scene with its neighbours.
  const [play, setPlay] = useState<{ from?: number; to?: number } | null>(null);
  const voiceState = (detail.stages ?? []).find((st) => st.stage === "voice");
  const voiceStale = voiceState?.status === "stale" ? "La voix est à refaire : l'aperçu joue l'ancienne voix." : null;
  const [filter, setFilter] = useState("all");
  const [character, setCharacter] = useState("");
  const counts = (status: string) => scenes.filter((s) => sceneStatus(s) === status).length;
  const allChoices: [string, string, number][] = [
    ["all", "Toutes", scenes.length],
    ["to_validate", "À valider", counts("to_validate")],
    ["stale", "À revalider", counts("stale")],
    ["failed", "En échec", counts("failed")],
  ];
  // A filter with no scene is not offered.
  const filterChoices = allChoices.filter(([id, , n]) => id === "all" || n > 0);
  const activeFilter = filterChoices.some(([id]) => id === filter) ? filter : "all";
  const castChoices = (detail.cast ?? [])
    .map((c) => ({ id: c.id, name: c.name, n: scenes.filter((s) => s.shot?.characters?.includes(c.id)).length }))
    .filter((c) => c.n > 0);
  const reference = character ? (detail.cast ?? []).find((c) => c.id === character) : undefined;
  const shownScenes = scenes.filter(
    (s) =>
      (activeFilter === "all" || sceneStatus(s) === activeFilter) &&
      (!character || s.shot?.characters?.includes(character)),
  );
  return (
    <section className="scene-board" aria-label="Tableau de scènes">
      <BoardHeader
        run={run}
        scenes={scenes}
        busy={busy}
        month={month}
        layers={layers}
        ambience={ambience}
        models={models}
        onModels={onModels}
        fail={fail}
        task={task}
        selectScenes={selectScenes}
      />

      {play ? (
        <PreviewPlayer
          key={`${play.from ?? "all"}-${play.to ?? "all"}`}
          run={run}
          detail={detail}
          from={play.from}
          to={play.to}
          autoplay
          voiceStale={voiceStale}
          onScene={choose}
          onClose={() => setPlay(null)}
        />
      ) : null}
      <div className="strip-row">
        {sheet ? null : (
          <ol className="filmstrip" aria-label="Scènes de la vidéo" ref={strip}>
            {scenes.map((s) => (
              <li key={s.index}>{tile(s, false)}</li>
            ))}
          </ol>
        )}
        <Button size="small" onClick={() => setPlay({})}>
          Lire toute la vidéo
        </Button>
        <Button size="small" aria-pressed={sheet} onClick={() => onSheet?.(!sheet)}>
          {sheet ? "Revenir à une scène" : "Voir la planche"}
        </Button>
      </div>

      {sheet ? (
        <ContactSheet
          run={run}
          filterChoices={filterChoices}
          filter={filter}
          setFilter={setFilter}
          castChoices={castChoices}
          character={character}
          setCharacter={setCharacter}
          reference={reference}
          shownScenes={shownScenes}
          tile={(s) => tile(s, true)}
        />
      ) : null}

      {scene && !sheet ? (
        <ScenePanel
          key={scene.index}
          run={run}
          scene={scene}
          cast={detail.cast ?? []}
          proposal={proposal}
          onRewrite={onRewrite}
          busy={busy}
          drawing={drawing.includes(scene.index)}
          layerStatus={layerStatus}
          taskText={taskText}
          models={models}
          assembly={assembly}
          alerts={alertsOf(scene.index).map((a) => a.message)}
          version={detail.version}
          total={scenes.length}
          previous={position > 0 ? scenes[position - 1].index : null}
          next={position >= 0 && position < scenes.length - 1 ? scenes[position + 1].index : null}
          onChoose={choose}
          onPlayNeighbours={(first, last) => setPlay({ from: first, to: last })}
          onJob={onJob}
          reload={() => {
            reload();
            void loadAssembly();
          }}
          onError={onError}
          task={task}
          onSelect={(checked) => selectOne(scene.index, checked)}
          ambience={ambience}
          onAmbience={setAmbience}
          diagram={diagram}
          onDiagram={onDiagram}
          archiveEnabled={detail.archive_enabled ?? false}
        />
      ) : null}
      {nextWaiting && scene && nextWaiting.index !== scene.index ? (
        <p className="small">
          <LinkButton className="small" onClick={() => choose(nextWaiting.index)}>
            Aller à la prochaine scène à valider (scène {nextWaiting.index + 1})
          </LinkButton>
        </p>
      ) : null}
    </section>
  );
}
