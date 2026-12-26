import { useEffect, useState } from "react";
import { MusicPicker } from "./MusicPicker";
import { Radio } from "../../ui/inputs";
import { getAssembly, saveAssembly } from "../../api/scenes";

interface Assembly {
  music: string | null;
  music_default: string;
  pauses: string;
  duration_seconds: number | null;
  pause_seconds: number;
  speed: number;
  speed_choices: number[];
  voice_speed: number;
  fast_groups: number;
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

/** « 1,15 » */
const decimal = (value: number) => String(value).replace(".", ",");

/** A tolerant reading of the answer: a missing field means « nothing chosen » (the page never breaks on it). */
function normalised(loaded: Partial<Assembly>): Assembly {
  return {
    music: loaded.music ?? null,
    music_default: loaded.music_default ?? "none",
    pauses: loaded.pauses ?? "none",
    duration_seconds: loaded.duration_seconds ?? null,
    pause_seconds: loaded.pause_seconds ?? 0,
    speed: loaded.speed ?? 1,
    speed_choices: loaded.speed_choices ?? [],
    voice_speed: loaded.voice_speed ?? 1,
    fast_groups: loaded.fast_groups ?? 0,
  };
}

/**
 * The choices of the edit for this video, saved at once (free: nothing is made, the next « Assembler » applies
 * them): the pauses, the reading speed and the music.
 */
export function AssemblyEffects({
  run,
  disabled,
  notMade = false,
  onSaved,
}: {
  run: string;
  disabled: boolean;
  /** The video is not assembled yet: say what to do here (the choices are made before the assembly). */
  notMade?: boolean;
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

  // A field the request does not mention keeps its value.
  const save = (body: { pauses?: string; music?: string; speed?: number }) => {
    setError(null);
    return saveAssembly<Assembly>(run, body).then(
      (next) => {
        setState(normalised(next));
        setSaved(true);
        onSaved?.();
      },
      (e: Error) => setError(e.message),
    );
  };

  return (
    <div className="assembly-effects" aria-label="Habillage du montage">
      <h4>Habillage</h4>
      {notMade ? (
        <p className="small assembly-intro">
          Choisissez la musique, les pauses et la vitesse, puis assemblez la vidéo. Rien n'est payant.
        </p>
      ) : null}
      <p className="small muted">
        La vidéo est un schéma animé filmé en continu, sans coupure. Rien ne décale l'image par rapport à la voix.
      </p>
      <fieldset className="pauses" disabled={disabled}>
        <legend>Pauses</legend>
        {PAUSES.map(([value, label]) => (
          <Radio
            key={value}
            name="pauses"
            label={label}
            checked={state.pauses === value}
            onChange={() => save({ pauses: value })}
          />
        ))}
        <p className="small muted">
          Laisse le temps de comprendre avant la phrase suivante.
          {state.duration_seconds != null
            ? ` Durée de la vidéo : ${length(state.duration_seconds)}, dont ${Math.round(state.pause_seconds)} s de pauses.`
            : ""}
        </p>
      </fieldset>
      {state.speed_choices.length > 1 ? (
        <fieldset className="pauses" disabled={disabled}>
          <legend>Vitesse de lecture</legend>
          {state.speed_choices.map((value) => (
            <Radio
              key={value}
              name="speed"
              label={decimal(value)}
              checked={state.speed === value}
              onChange={() => save({ speed: value })}
            />
          ))}
          <p className="small muted">
            Accélère la parole, pas les pauses entre les scènes. Gratuit, à écouter dans l'aperçu.
            {state.voice_speed !== 1 ? ` Cette voix a été faite à ${decimal(state.voice_speed)} : le choix s'y ajoute.` : ""}
          </p>
          {state.fast_groups > 0 ? (
            <p className="small">
              {state.fast_groups === 1 ? "1 passage se lit vite" : `${state.fast_groups} passages se lisent vite`} dans les
              sous-titres.
            </p>
          ) : null}
        </fieldset>
      ) : null}
      <MusicPicker
        value={state.music}
        fallback={state.music_default}
        disabled={disabled}
        compact
        onChoose={(music) => save({ music })}
      />
      {saved ? <p className="small">Choix enregistrés : ils s'appliquent au prochain « Assembler ».</p> : null}
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}
