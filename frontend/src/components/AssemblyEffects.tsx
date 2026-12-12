import { useEffect, useState } from "react";
import { api, json, type SceneView } from "../api/client";
import { MusicPicker } from "./MusicPicker";

interface Assembly {
  flash_scenes: number[];
  sfx: boolean | null;
  sfx_default: boolean;
  music: string | null;
  warnings: string[];
  music_default: string;
  title?: boolean;
  turn_scene: number | null;
  scenes: number;
}

/** A tolerant reading of the answer: a missing field means « nothing chosen » (the page never breaks on it). */
function normalised(loaded: Partial<Assembly>): Assembly {
  return {
    flash_scenes: Array.isArray(loaded.flash_scenes) ? loaded.flash_scenes : [],
    sfx: loaded.sfx ?? null,
    sfx_default: loaded.sfx_default ?? true,
    music: loaded.music ?? null,
    music_default: loaded.music_default ?? "none",
    title: loaded.title ?? false,
    warnings: Array.isArray(loaded.warnings) ? loaded.warnings : [],
    turn_scene: loaded.turn_scene ?? null,
    scenes: loaded.scenes ?? 0,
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
}: {
  run: string;
  scenes: SceneView[];
  disabled: boolean;
  /** The video is not assembled yet: say what to do here (the choices are made before the assembly). */
  notMade?: boolean;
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
  const save = (flash: number[], sfx: boolean | null, music?: string, title?: boolean) => {
    setError(null);
    const body: Record<string, unknown> = { flash_scenes: flash, sfx };
    if (music !== undefined) body.music = music;
    if (title !== undefined) body.title = title;
    api<Assembly>(url, json("PUT", body)).then(
      (next) => {
        setState(normalised(next));
        setSaved(true);
      },
      (e: Error) => setError(e.message),
    );
  };

  const flashOn = state.flash_scenes.length > 0;
  const sound = state.sfx ?? state.sfx_default;
  const toggleFlash = (on: boolean) => {
    // The first scene of the turn is proposed; the list below changes it.
    const first = state.turn_scene ?? (scenes.length > 1 ? 1 : 0);
    save(on ? [first] : [], state.sfx);
  };
  const toggleScene = (index: number) => {
    const next = state.flash_scenes.includes(index)
      ? state.flash_scenes.filter((n) => n !== index)
      : [...state.flash_scenes, index];
    save(next, state.sfx);
  };

  return (
    <div className="assembly-effects" aria-label="Effets du montage">
      <h4>Effets</h4>
      {notMade ? (
        <p className="small assembly-intro">
          Choisissez la musique, les flashs et les sons, puis assemblez la vidéo. Rien n'est payant.
        </p>
      ) : null}
      <p className="small muted">
        Le zoom rapide à chaque coupe et le mot clé sont toujours là. Aucun effet ne décale l'image par rapport à la voix.
      </p>
      <label>
        <input type="checkbox" checked={flashOn} disabled={disabled} onChange={(e) => toggleFlash(e.target.checked)} /> Flash
        blanc
      </label>
      {state.warnings.map((warning) => (
        <p key={warning} className="warning small" role="status">
          {warning}
        </p>
      ))}
      {flashOn ? (
        <ul className="flash-scenes" aria-label="Scènes avec un flash">
          {scenes.map((scene) => (
            <li key={scene.index}>
              <label className="small">
                <input
                  type="checkbox"
                  checked={state.flash_scenes.includes(scene.index)}
                  disabled={disabled || scene.index === 0}
                  onChange={() => toggleScene(scene.index)}
                />{" "}
                Scène {scene.index} : {scene.text}
                {scene.index === 0 ? <span className="muted"> (pas de flash sur la première image)</span> : null}
              </label>
            </li>
          ))}
        </ul>
      ) : null}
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
      <MusicPicker
        value={state.music}
        fallback={state.music_default}
        disabled={disabled}
        onChoose={(music) => save(state.flash_scenes, state.sfx, music)}
      />
      <label>
        <input
          type="checkbox"
          checked={state.title ?? false}
          disabled={disabled}
          onChange={(e) => save(state.flash_scenes, state.sfx, undefined, e.target.checked)}
        />{" "}
        Titre à l'écran pendant l'accroche (test)
      </label>
      <p className="small muted">
        Le titre court s'affiche 2 secondes en haut, sans l'emoji. Il peut aider sans le son, mais répéter la voix peut
        nuire : seule la mesure tranchera.
      </p>
      {saved ? <p className="small">Choix enregistrés : ils s'appliquent au prochain « Assembler ».</p> : null}
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
