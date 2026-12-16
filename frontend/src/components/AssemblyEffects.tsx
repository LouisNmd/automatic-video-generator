import { useEffect, useState } from "react";
import { api, json, type SceneView } from "../api/client";
import { sceneNumber } from "../format";
import { MusicPicker } from "./MusicPicker";

interface Assembly {
  flash_scenes: number[];
  sfx: boolean | null;
  sfx_default: boolean;
  music: string | null;
  warnings: string[];
  music_default: string;
  turn_scene: number | null;
  scenes: number;
  /** The chosen cuts (scenes 1 to N-1); null = automatic. */
  whoosh_scenes: number[] | null;
  whoosh_auto: number[];
}

/** A tolerant reading of the answer: a missing field means « nothing chosen » (the page never breaks on it). */
function normalised(loaded: Partial<Assembly>): Assembly {
  return {
    flash_scenes: Array.isArray(loaded.flash_scenes) ? loaded.flash_scenes : [],
    sfx: loaded.sfx ?? null,
    sfx_default: loaded.sfx_default ?? true,
    music: loaded.music ?? null,
    music_default: loaded.music_default ?? "none",
    warnings: Array.isArray(loaded.warnings) ? loaded.warnings : [],
    turn_scene: loaded.turn_scene ?? null,
    scenes: loaded.scenes ?? 0,
    whoosh_scenes: Array.isArray(loaded.whoosh_scenes) ? loaded.whoosh_scenes : null,
    whoosh_auto: Array.isArray(loaded.whoosh_auto) ? loaded.whoosh_auto : [],
  };
}

/**
 * The choices of the edit for this video, saved at once (free: nothing is made, the next « Assembler » applies
 * them): the white flash on chosen scenes (off by default) and the sound design.
 */
export function AssemblyEffects({
  run,
  scenes,
  disabled,
  notMade = false,
  onOpenScene,
}: {
  run: string;
  scenes: SceneView[];
  disabled: boolean;
  /** The video is not assembled yet: say what to do here (the choices are made before the assembly). */
  notMade?: boolean;
  /** Opens a scene in the board (the per-scene choices are made there). */
  onOpenScene?: (index: number) => void;
}) {
  const [state, setState] = useState<Assembly | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const url = `/api/runs/${encodeURIComponent(run)}/assembly`;

  useEffect(() => {
    api<Assembly>(url).then((loaded) => setState(normalised(loaded)), (e: Error) => setError(e.message));
  }, [url]);

  if (!state) return error ? <p className="error small">{error}</p> : null;

  // `music` is only sent when it changes: a request without it leaves the choice of the video as it is.
  // `whoosh` is only sent when it changes too: `null` goes back to automatic, a list is the chosen cuts.
  const save = (flash: number[], sfx: boolean | null, music?: string, whoosh?: number[] | null) => {
    setError(null);
    const body: Record<string, unknown> = { flash_scenes: flash, sfx };
    if (music !== undefined) body.music = music;
    if (whoosh !== undefined) body.whoosh_scenes = whoosh;
    api<Assembly>(url, json("PUT", body)).then(
      (next) => {
        setState(normalised(next));
        setSaved(true);
      },
      (e: Error) => setError(e.message),
    );
  };

  const sound = state.sfx ?? state.sfx_default;
  const turn = state.turn_scene ?? (scenes.length > 1 ? 1 : 0);
  const whooshes = state.whoosh_scenes ?? state.whoosh_auto;

  /** « scènes 2, 8 et 12 », each number opening the scene (the choices themselves are made in each scene). */
  const sceneLinks = (list: number[]) =>
    list.map((index, n) => (
      <span key={index}>
        {n === 0 ? "" : n === list.length - 1 ? " et " : ", "}
        {onOpenScene ? (
          <button type="button" className="link small" onClick={() => onOpenScene(index)}>
            {sceneNumber(index)}
          </button>
        ) : (
          sceneNumber(index)
        )}
      </span>
    ));
  const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

  return (
    <div className="assembly-effects" aria-label="Effets du montage">
      <h4>Habillage</h4>
      {notMade ? (
        <p className="small assembly-intro">
          Choisissez la musique et les sons, puis assemblez la vidéo. Rien n'est payant.
        </p>
      ) : null}
      <p className="small muted">
        Le zoom rapide à chaque coupe et le mot clé sont toujours là. Aucun effet ne décale l'image par rapport à la voix.
      </p>
      {state.warnings.map((warning) => (
        <p key={warning} className="warning small" role="status">
          {warning}
        </p>
      ))}
      <label>
        <input
          type="checkbox"
          checked={sound}
          disabled={disabled}
          onChange={(e) => save(state.flash_scenes, e.target.checked)}
        />{" "}
        Habillage sonore
      </label>
      <p className="small muted">
        Whoosh sur les coupes, impact sur le mot clé et sur le flash, montée avant le retournement.
        {state.sfx === null ? " (réglage général)" : " (choix pour cette vidéo)"}
      </p>
      <ul className="effects-summary" aria-label="Flashs et whooshs">
        <li className="small">
          {state.flash_scenes.length ? (
            <>
              {state.flash_scenes.length} {plural(state.flash_scenes.length, "flash blanc", "flashs blancs")} :{" "}
              {plural(state.flash_scenes.length, "scène", "scènes")} {sceneLinks(state.flash_scenes)}.
            </>
          ) : (
            <>
              Aucun flash blanc.{" "}
              <button type="button" className="link small" disabled={disabled} onClick={() => save([turn], state.sfx)}>
                Ajouter un flash sur le retournement (scène {sceneNumber(turn)})
              </button>
            </>
          )}
        </li>
        <li className="small">
          {!sound ? (
            "Pas de whoosh : l'habillage sonore est désactivé."
          ) : whooshes.length ? (
            <>
              {whooshes.length} {plural(whooshes.length, "whoosh", "whooshs")}{" "}
              {state.whoosh_scenes === null ? "(automatique)" : "(choisis)"} : {plural(whooshes.length, "scène", "scènes")}{" "}
              {sceneLinks(whooshes)}.
            </>
          ) : (
            "Aucun whoosh."
          )}
          {state.whoosh_scenes !== null ? (
            <>
              {" "}
              <button
                type="button"
                className="link small"
                disabled={disabled}
                onClick={() => save(state.flash_scenes, state.sfx, undefined, null)}
              >
                Revenir à l'automatique
              </button>
            </>
          ) : null}
        </li>
      </ul>
      <p className="small muted">Flashs et whooshs se règlent dans chaque scène.</p>
      <MusicPicker
        value={state.music}
        fallback={state.music_default}
        disabled={disabled}
        compact
        onChoose={(music) => save(state.flash_scenes, state.sfx, music)}
      />
      {saved ? <p className="small">Choix enregistrés : ils s'appliquent au prochain « Assembler ».</p> : null}
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
