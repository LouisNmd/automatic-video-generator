import { Notice } from "../../ui/Notice";
import { useEffect, useState } from "react";
import { type SceneView } from "../../api/client";
import { sceneNumber } from "../../format";
import { MusicPicker } from "./MusicPicker";
import { LinkButton } from "../../ui/Button";
import { Radio } from "../../ui/inputs";
import { getAssembly, saveAssembly } from "../../api/scenes";

interface Assembly {
  flash_scenes: number[];
  music: string | null;
  warnings: string[];
  music_default: string;
  turn_scene: number | null;
  scenes: number;
  pauses: string;
  duration_seconds: number | null;
  pause_seconds: number;
}

const PAUSES = [
  ["none", "Aucune"],
  ["light", "Légères"],
  ["normal", "Normales"],
  ["long", "Longues"],
] as const;

/** « 1 min 43 », or « 43 s » under a minute. */
function length(seconds: number) {
  const total = Math.round(seconds);
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, "0")}`;
}

/** A tolerant reading of the answer: a missing field means « nothing chosen » (the page never breaks on it). */
function normalised(loaded: Partial<Assembly>): Assembly {
  return {
    flash_scenes: Array.isArray(loaded.flash_scenes) ? loaded.flash_scenes : [],
    music: loaded.music ?? null,
    music_default: loaded.music_default ?? "none",
    warnings: Array.isArray(loaded.warnings) ? loaded.warnings : [],
    turn_scene: loaded.turn_scene ?? null,
    scenes: loaded.scenes ?? 0,
    pauses: loaded.pauses ?? "none",
    duration_seconds: loaded.duration_seconds ?? null,
    pause_seconds: loaded.pause_seconds ?? 0,
  };
}

/**
 * The choices of the edit for this video, saved at once (free: nothing is made, the next « Assembler » applies
 * them): the white flash on chosen scenes (off by default) and the music.
 */
export function AssemblyEffects({
  run,
  scenes,
  disabled,
  notMade = false,
  onOpenScene,
  onSaved,
}: {
  run: string;
  scenes: SceneView[];
  disabled: boolean;
  /** The video is not assembled yet: say what to do here (the choices are made before the assembly). */
  notMade?: boolean;
  /** Opens a scene in the board (the per-scene choices are made there). */
  onOpenScene?: (index: number) => void;
  /** A choice was saved: the page reads the state of the stage again (#480). */
  onSaved?: () => void;
}) {
  const [state, setState] = useState<Assembly | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  

  useEffect(() => {
    getAssembly<Assembly>(run).then((loaded) => setState(normalised(loaded)), (e: Error) => setError(e.message));
  }, [run]);

  if (!state) return error ? <p className="error small">{error}</p> : null;

  const savePauses = (pauses: string) => {
    setError(null);
    return saveAssembly<Assembly>(run, { flash_scenes: state.flash_scenes, pauses }).then(
      (next) => {
        setState(normalised(next));
        setSaved(true);
        onSaved?.();
      },
      (e: Error) => setError(e.message),
    );
  };

  // `music` is only sent when it changes: a request without it leaves the choice of the video as it is.
  const save = (flash: number[], music?: string) => {
    setError(null);
    const body: Record<string, unknown> = { flash_scenes: flash };
    if (music !== undefined) body.music = music;
    return saveAssembly<Assembly>(run, body).then(
      (next) => {
        setState(normalised(next));
        setSaved(true);
        onSaved?.();
      },
      (e: Error) => setError(e.message),
    );
  };

  const turn = state.turn_scene ?? (scenes.length > 1 ? 1 : 0);

  /** « scènes 2, 8 et 12 », each number opening the scene (the choices themselves are made in each scene). */
  const sceneLinks = (list: number[]) =>
    list.map((index, n) => (
      <span key={index}>
        {n === 0 ? "" : n === list.length - 1 ? " et " : ", "}
        {onOpenScene ? (
          <LinkButton className="small" onClick={() => onOpenScene(index)}>
            {sceneNumber(index)}
          </LinkButton>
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
          Choisissez la musique et les effets, puis assemblez la vidéo. Rien n'est payant.
        </p>
      ) : null}
      <p className="small muted">
        Le zoom rapide à chaque coupe et le mot clé sont toujours là. Aucun effet ne décale l'image par rapport à la voix.
      </p>
      {state.warnings.map((warning) => (
        <Notice tone="attention" key={warning} className="small">
          {warning}
        </Notice>
      ))}
      <ul className="effects-summary" aria-label="Flashs">
        <li className="small">
          {state.flash_scenes.length ? (
            <>
              {state.flash_scenes.length} {plural(state.flash_scenes.length, "flash blanc", "flashs blancs")} :{" "}
              {plural(state.flash_scenes.length, "scène", "scènes")} {sceneLinks(state.flash_scenes)}.
            </>
          ) : (
            <>
              Aucun flash blanc.{" "}
              <LinkButton className="small" disabled={disabled} onClick={() => save([turn])}>
                Ajouter un flash sur le retournement (scène {sceneNumber(turn)})
              </LinkButton>
            </>
          )}
        </li>
      </ul>
      <p className="small muted">Les flashs se règlent dans chaque scène.</p>
      <fieldset className="pauses" disabled={disabled}>
        <legend>Pauses</legend>
        {PAUSES.map(([value, label]) => (
          <Radio
            key={value}
            name="pauses"
            label={label}
            checked={state.pauses === value}
            onChange={() => savePauses(value)}
          />
        ))}
        <p className="small muted">
          Laisse le temps de comprendre avant la phrase suivante.
          {state.duration_seconds != null
            ? ` Durée de la vidéo : ${length(state.duration_seconds)}, dont ${Math.round(state.pause_seconds)} s de pauses.`
            : ""}
        </p>
      </fieldset>
      <MusicPicker
        value={state.music}
        fallback={state.music_default}
        disabled={disabled}
        compact
        onChoose={(music) => save(state.flash_scenes, music)}
      />
      {saved ? <p className="small">Choix enregistrés : ils s'appliquent au prochain « Assembler ».</p> : null}
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
