import { useEffect, useMemo, useRef, useState } from "react";
import { mediaUrl, type RunDetail, type SceneView } from "../api/client";

/** A word without its case and punctuation, to find the scene's key word in what is said. */
const plain = (text: string) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/** The scene being said at ``time``: the last one that has started, kept inside the range played. */
export function sceneAt(scenes: SceneView[], time: number): SceneView | null {
  let found: SceneView | null = null;
  for (const scene of scenes) {
    if ((scene.start ?? 0) <= time + 1e-6) found = scene;
  }
  return found ?? scenes[0] ?? null;
}

interface Props {
  run: string;
  detail: RunDetail;
  /** First and last scene played (0-based, included); the whole video when absent. */
  from?: number;
  to?: number;
  /** Starts playing at once (the person has just clicked a button). */
  autoplay?: boolean;
  /** Told when the scene shown changes, so that the strip can follow. */
  onScene?: (index: number) => void;
  /** Says the voice is to be redone: the old one is played, with a warning. */
  voiceStale?: string | null;
  onClose?: () => void;
}

/**
 * A preview of the rhythm (#236): the voice, with the still image of the scene being said and its words under it.
 * Nothing is rendered, no task is started and nothing is paid: it only reads files that already exist. The reference
 * time is the audio's own ``currentTime``, never a timer, so the image cannot drift from the voice.
 */
export function PreviewPlayer({ run, detail, from, to, autoplay = false, onScene, voiceStale, onClose }: Props) {
  const audio = useRef<HTMLAudioElement>(null);
  const scenes = useMemo(() => {
    const all = (detail.scenes ?? []).filter((s) => s.start != null && s.duration != null);
    return all.filter((s) => (from === undefined || s.index >= from) && (to === undefined || s.index <= to));
  }, [detail.scenes, from, to]);
  const begin = scenes[0]?.start ?? 0;
  const last = scenes[scenes.length - 1];
  const end = last ? (last.start ?? 0) + (last.duration ?? 0) : 0;
  const [time, setTime] = useState(begin);
  const [playing, setPlaying] = useState(false);
  const voice = detail.voice;
  const voiceVersion = voice?.version;

  const scene = sceneAt(scenes, time);
  const next = scene ? scenes.find((s) => s.index === scene.index + 1) : undefined;

  // The audio is the clock: read at each frame while it plays.
  useEffect(() => {
    const element = audio.current;
    if (!element) return;
    let frame = 0;
    const tick = () => {
      const now = element.currentTime;
      if (end > 0 && now >= end - 1e-3) {
        element.pause();
        setTime(end - 1e-3);
        return;
      }
      setTime(now);
      frame = requestAnimationFrame(tick);
    };
    const onPlay = () => {
      // One playback at a time in the page.
      document.querySelectorAll("audio, video").forEach((other) => {
        if (other !== element) (other as HTMLMediaElement).pause();
      });
      setPlaying(true);
      frame = requestAnimationFrame(tick);
    };
    const onPause = () => {
      cancelAnimationFrame(frame);
      setPlaying(false);
      setTime(element.currentTime);
    };
    const onSeek = () => setTime(element.currentTime);
    element.addEventListener("play", onPlay);
    element.addEventListener("pause", onPause);
    element.addEventListener("seeked", onSeek);
    return () => {
      cancelAnimationFrame(frame);
      element.removeEventListener("play", onPlay);
      element.removeEventListener("pause", onPause);
      element.removeEventListener("seeked", onSeek);
    };
  }, [end, voiceVersion]);

  // Starts at the first scene of the range; a voice redone meanwhile stops the reading and starts again from there.
  useEffect(() => {
    const element = audio.current;
    if (!element) return;
    const start = () => {
      element.currentTime = begin;
      setTime(begin);
      if (autoplay) void (element.play() as Promise<void> | undefined)?.catch(() => undefined);
    };
    element.pause();
    if (element.readyState >= 1) start();
    else element.addEventListener("loadedmetadata", start, { once: true });
    return () => element.removeEventListener("loadedmetadata", start);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [begin, voiceVersion]);

  // The strip follows the scene being said.
  const shownIndex = scene?.index;
  useEffect(() => {
    if (playing && shownIndex !== undefined) onScene?.(shownIndex);
  }, [shownIndex, playing, onScene]);

  // Only the next image is loaded in advance.
  const nextImage = next?.image ? mediaUrl(run, next.image) : null;
  useEffect(() => {
    if (nextImage) new Image().src = nextImage;
  }, [nextImage]);

  const goTo = (target: number) => {
    const element = audio.current;
    if (!element) return;
    element.currentTime = target;
    setTime(target);
  };
  const toggle = () => {
    const element = audio.current;
    if (!element) return;
    if (element.paused) {
      if (time >= end - 0.05) goTo(begin);
      void (element.play() as Promise<void> | undefined)?.catch(() => undefined);
    } else element.pause();
  };

  if (!voice) return <p className="small muted">Pas encore de voix : l'aperçu a besoin du minutage de la voix.</p>;
  if (scenes.length === 0) return <p className="small muted">Pas de minutage des scènes : l'aperçu n'est pas disponible.</p>;

  const total = Math.max(end - begin, 0.001);
  const keys = new Set((scene?.emphasis ?? "").split(/\s+/).map(plain).filter(Boolean));
  const activeWord = (scene?.words ?? []).reduce((found, w, i) => (w.start <= time + 1e-6 ? i : found), -1);

  return (
    <section className="preview-player" aria-label="Aperçu du rythme">
      <p className="small muted">Aperçu : images fixes, sans animation, musique ni bruitages.</p>
      {voiceStale ? <p className="warn small">{voiceStale}</p> : null}
      <audio ref={audio} preload="metadata" src={mediaUrl(run, voice)} />
      <div className="preview-frame">
        {scene?.image ? (
          <img className="preview-image" src={mediaUrl(run, scene.image)} alt={`Image de la scène ${scene.index + 1}`} />
        ) : (
          <div className="preview-image preview-missing" role="img" aria-label={`Image de la scène ${scene?.index !== undefined ? scene.index + 1 : ""} manquante`}>
            {scene?.text}
          </div>
        )}
      </div>
      <p className="preview-words" aria-live="off" aria-label="Mots dits">
        {(scene?.words ?? []).length === 0 ? (
          <span>{scene?.text}</span>
        ) : (
          (scene?.words ?? []).map((w, i) => (
            <span
              key={`${w.start}-${i}`}
              className={`word${i === activeWord ? " word-active" : i < activeWord ? " word-past" : ""}${keys.has(plain(w.text)) ? " word-key" : ""}`}
            >
              {w.text}{" "}
            </span>
          ))
        )}
      </p>
      <div className="actions">
        <button type="button" className="small" onClick={toggle}>
          {playing ? "Pause" : "Lire"}
        </button>
        <span className="small muted">
          Scène {scene ? scene.index + 1 : "–"} · {Math.max(0, time - begin).toFixed(1)} s / {total.toFixed(1)} s
        </span>
        {onClose ? (
          <button type="button" className="small" onClick={onClose}>
            Fermer l'aperçu
          </button>
        ) : null}
      </div>
      <ol className="preview-bar" aria-label="Barre de temps par scène">
        {scenes.map((s) => (
          <li key={s.index} style={{ flexGrow: s.duration ?? 1 }}>
            <button
              type="button"
              className={`preview-seg${s.index === scene?.index ? " preview-seg-current" : ""}`}
              aria-label={`Aller à la scène ${s.index + 1}`}
              aria-current={s.index === scene?.index ? "true" : undefined}
              onClick={() => goTo(s.start ?? begin)}
            >
              {s.index + 1}
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
