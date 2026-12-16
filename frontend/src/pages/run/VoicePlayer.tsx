import { useEffect, useMemo, useRef, useState } from "react";
import { mediaUrl, type RunDetail } from "../../api/client";
import { activeIndex, flattenWords } from "../../timeline";

/** The voice-over with the text highlighted word by word; a click on a scene plays from its start. */
export function VoicePlayer({
  run,
  detail,
  seekRef,
}: {
  run: string;
  detail: RunDetail;
  seekRef: React.MutableRefObject<((t: number) => void) | null>;
}) {
  const audio = useRef<HTMLAudioElement>(null);
  const [time, setTime] = useState(-1);
  const words = useMemo(() => flattenWords(detail.scenes ?? []), [detail.scenes]);
  const current = activeIndex(words, time);

  useEffect(() => {
    let frame = 0;
    const tick = () => {
      if (audio.current) setTime(audio.current.currentTime);
      frame = requestAnimationFrame(tick);
    };
    const element = audio.current;
    const start = () => (frame = requestAnimationFrame(tick));
    const stop = () => cancelAnimationFrame(frame);
    element?.addEventListener("play", start);
    element?.addEventListener("pause", stop);
    element?.addEventListener("seeked", () => element && setTime(element.currentTime));
    return () => {
      stop();
      element?.removeEventListener("play", start);
      element?.removeEventListener("pause", stop);
    };
  }, []);

  useEffect(() => {
    seekRef.current = (t: number) => {
      if (!audio.current) return;
      audio.current.currentTime = t;
      setTime(t);
      const playing = audio.current.play() as Promise<void> | undefined;
      playing?.catch(() => undefined);
    };
  }, [seekRef]);

  if (!detail.voice) return <p className="muted">Pas encore de voix.</p>;
  return (
    <div className="voice">
      <audio ref={audio} controls preload="metadata" src={mediaUrl(run, detail.voice)} />
      <p className="karaoke" aria-label="Texte lu">
        {words.length === 0 ? <span className="muted">Pas de minutage des mots.</span> : null}
        {words.map((w, i) => (
          <span
            key={`${w.start}-${i}`}
            className={i === current ? "word word-active" : i < current ? "word word-past" : "word"}
            data-scene={w.scene}
            onClick={() => seekRef.current?.(w.start)}
          >
            {w.text}{" "}
          </span>
        ))}
      </p>
    </div>
  );
}
