import { useEffect, useRef, useState } from "react";
import { type Schemas } from "../../api/client";
import { Button, LinkButton } from "../../ui/Button";
import { Radio } from "../../ui/inputs";
import { listMusic } from "../../api/music";

export type MusicTrack = Schemas["MusicView"];

const NONE = "none";
const USER_PREFIX = "user:";
const MIME: Record<string, string> = { mp3: "audio/mpeg", m4a: "audio/mp4", wav: "audio/wav", flac: "audio/flac", ogg: "audio/ogg" };

/** False when the window's WebKit cannot play this file of the user's folder (Safari 15 does not read Ogg Vorbis):
 * the assembly by ffmpeg still works, only the preview does not. Shipped tracks are MP3. */
function canListen(track: MusicTrack): boolean {
  if (!track.id.startsWith(USER_PREFIX)) return true;
  const mime = MIME[track.id.split(".").pop()?.toLowerCase() ?? ""];
  return !mime || document.createElement("audio").canPlayType(mime) !== "";
}

function minutes(seconds: number): string {
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Tracks grouped by mood, in the order the server sends them (the user's own music is last). */
function byMood(tracks: MusicTrack[]): [string, MusicTrack[]][] {
  const groups = new Map<string, MusicTrack[]>();
  for (const track of tracks) groups.set(track.mood, [...(groups.get(track.mood) ?? []), track]);
  return [...groups.entries()];
}

/**
 * The background music of this video: the CC0 tracks grouped by mood, each one can be listened to (one at a time),
 * and « Aucune musique ». `value` is the choice of the video (null = the default one, shown as chosen).
 */
export function MusicPicker({
  value,
  fallback,
  disabled,
  onChoose,
  compact = false,
}: {
  value: string | null;
  fallback: string;
  disabled: boolean;
  onChoose: (music: string) => void;
  /** Show the chosen track and two others, with « Voir toutes les musiques » (#230); the behaviour is the same. */
  compact?: boolean;
}) {
  const [all, setAll] = useState(false);
  const [tracks, setTracks] = useState<MusicTrack[] | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    listMusic<MusicTrack[]>().then(
      (loaded) => setTracks(Array.isArray(loaded) ? loaded : []),
      () => setTracks([]),
    );
    return () => audio.current?.pause();
  }, []);

  const listen = (track: MusicTrack) => {
    if (!audio.current) audio.current = new Audio();
    const player = audio.current;
    player.pause(); // only one track plays at a time
    if (playing === track.id) {
      setPlaying(null);
      return;
    }
    player.src = track.listen_url;
    player.onended = () => setPlaying(null);
    setPlaying(track.id);
    Promise.resolve(player.play()).catch(() => setPlaying(null));
  };

  if (!tracks) return null;
  const chosen = value ?? fallback;
  const folded = compact && !all;
  // Folded: the chosen track first, then the first others, three at most. Every track stays reachable.
  const shown = folded
    ? [...tracks.filter((t) => t.id === chosen), ...tracks.filter((t) => t.id !== chosen)].slice(0, 3)
    : tracks;
  const chosenTitle =
    chosen === NONE || chosen === "" ? "aucune musique" : (tracks.find((t) => t.id === chosen)?.title ?? "musique choisie");
  return (
    <fieldset className="music-picker" disabled={disabled}>
      <legend>Musique de fond</legend>
      <p className="small muted music-current">
        {value === null ? "Musique utilisée si vous ne changez rien" : "Musique utilisée"} : {chosenTitle}.
      </p>
      <label className={chosen === NONE || chosen === "" ? "music-chosen" : undefined}>
        <Radio name="music" checked={chosen === NONE || chosen === ""} onChange={() => onChoose(NONE)} />{" "}
        Aucune musique
      </label>
      {tracks.length === 0 ? <p className="small muted">Aucune musique disponible.</p> : null}
      {(folded ? [["", shown] as [string, MusicTrack[]]] : byMood(tracks)).map(([mood, items]) => (
        <div key={mood || "folded"} role="group" aria-label={mood || "Musiques proposées"}>
          {mood ? <h5>{mood}</h5> : null}
          {items.some((t) => t.id === "mine") ? (
            <p className="small muted">Prenez une musique instrumentale : des paroles chantées gênent la compréhension de la voix.</p>
          ) : null}
          <ul className="music-tracks">
            {items.map((track) => (
              <li key={track.id} className={chosen === track.id ? "music-chosen" : undefined}>
                <label>
                  <Radio name="music" checked={chosen === track.id} onChange={() => onChoose(track.id)} />{" "}
                  {track.title}
                  {track.artist ? ` — ${track.artist}` : ""} <span className="muted small">({minutes(track.duration)})</span>
                </label>{" "}
                <Button size="small"
                  aria-label={`${playing === track.id ? "Arrêter" : "Écouter"} ${track.title}`}
                  disabled={!canListen(track)}
                  title={canListen(track) ? undefined : "Ce format ne se lit pas ici : la musique reste utilisable dans la vidéo."}
                  onClick={() => listen(track)}
                >
                  {playing === track.id ? "■" : "▶"}
                </Button>
                {canListen(track) ? null : (
                  <span className="muted small"> Écoute impossible dans l'app (format non lu), mais la vidéo l'utilisera.</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {compact && tracks.length > shown.length ? (
        <LinkButton className="small" onClick={() => setAll(true)}>
          Voir toutes les musiques ({tracks.length})
        </LinkButton>
      ) : null}
      {compact && all ? (
        <LinkButton className="small" onClick={() => setAll(false)}>
          Réduire la liste
        </LinkButton>
      ) : null}
      {chosen === "mine" || chosen.startsWith(USER_PREFIX) ? (
        <p className="small muted">
          Musique instrumentale conseillée. Une musique du commerce peut être signalée par YouTube (Content ID) : vérifiez
          ses droits.
        </p>
      ) : null}
    </fieldset>
  );
}
