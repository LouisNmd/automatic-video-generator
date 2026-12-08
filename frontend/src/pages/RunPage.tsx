import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, json, mediaUrl, type RunDetail, type SceneView } from "../api/client";
import { StepBadges } from "../components/StepBadges";
import { PLATFORM_LABELS, STEP_LABELS, formatDate, formatUsd } from "../format";
import { activeIndex, clock, flattenWords } from "../timeline";

export const BEAT_LABELS: Record<string, string> = {
  hook: "Accroche",
  context: "Contexte",
  stakes: "Enjeux",
  turn: "Bascule",
  payoff: "Chute",
};

const CAMERA_LABELS: Record<string, string> = {
  static: "plan fixe",
  slow_push_in: "lente avancée",
  slow_pull_out: "lent recul",
  slow_pan: "lent panoramique",
  crash_zoom: "zoom brusque",
};

const IMAGE_KINDS: Record<string, string> = {
  generated: "générée",
  manual: "déposée à la main",
  missing: "manquante",
};

const CLIP_STATUS: Record<string, string> = {
  done: "clip prêt",
  manual: "clip déposé à la main",
  pending: "clip en cours chez le fournisseur",
  missing: "pas de clip",
};

/** Checklist ticks are kept in the interface only (this browser), never in the run. */
function useChecklist(run: string) {
  const key = `checklist:${run}`;
  const [ticked, setTicked] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(window.localStorage.getItem(key) ?? "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });
  const toggle = (id: string) =>
    setTicked((current) => {
      const next = { ...current, [id]: !current[id] };
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* storage unavailable: kept in memory */
      }
      return next;
    });
  return [ticked, toggle] as const;
}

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

function SceneCard({ run, scene, onPlay }: { run: string; scene: SceneView; onPlay: (t: number) => void }) {
  const clip = scene.clip;
  return (
    <article className="scene" aria-label={`Scène ${scene.index}`}>
      <div className="scene-media">
        {scene.image ? <img src={mediaUrl(run, scene.image)} alt={`Image clé de la scène ${scene.index}`} /> : <span className="thumb-empty">Image manquante</span>}
        <span className={`badge badge-${scene.image_kind}`}>{IMAGE_KINDS[scene.image_kind ?? "missing"]}</span>
      </div>
      <div className="scene-body">
        <header>
          <strong>Scène {scene.index}</strong>
          {scene.beat ? <span className="pill">{BEAT_LABELS[scene.beat] ?? scene.beat}</span> : null}
          {scene.start !== null && scene.start !== undefined ? (
            <button className="link" onClick={() => onPlay(scene.start ?? 0)}>
              ▶ {clock(scene.start)} ({(scene.duration ?? 0).toFixed(1)} s)
            </button>
          ) : null}
        </header>
        <p className="scene-text">{scene.text}</p>
        {scene.shot ? (
          <dl className="shot">
            <dt>Action</dt>
            <dd>{scene.shot.action}</dd>
            <dt>Caméra</dt>
            <dd>{CAMERA_LABELS[scene.shot.camera ?? ""] ?? scene.shot.camera}</dd>
            <dt>Lumière</dt>
            <dd>{scene.shot.light}</dd>
            <dt>Personnages</dt>
            <dd>{(scene.shot.characters ?? []).join(", ") || "aucun"}</dd>
          </dl>
        ) : (
          <p className="muted small">Pas de plan (script d'avant le format dessin animé).</p>
        )}
        {scene.prompt ? (
          <details>
            <summary className="small">Prompt envoyé</summary>
            <pre className="prompt">{scene.prompt}</pre>
          </details>
        ) : null}
        <p className="small">
          <span className={`pill clip-${clip?.status}`}>{CLIP_STATUS[clip?.status ?? "missing"]}</span>
          {clip?.duration ? ` ${clip.duration.toFixed(1)} s` : ""}
          {clip?.task_id && clip.status === "pending" ? <span className="muted"> tâche {clip.task_id}</span> : null}
        </p>
        {clip?.media ? <video className="clip" src={mediaUrl(run, clip.media)} controls muted preload="none" /> : null}
      </div>
    </article>
  );
}

export function RunPage({ id }: { id: string }) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ticked, toggle] = useChecklist(id);
  const seek = useRef<((t: number) => void) | null>(null);

  const load = useCallback(
    () =>
      api<RunDetail>(`/api/runs/${encodeURIComponent(id)}`).then(
        (d) => {
          setDetail(d);
          setError(null);
        },
        (e: Error) => setError(e.message),
      ),
    [id],
  );

  useEffect(() => {
    load();
    if (typeof EventSource === "undefined") return;
    const source = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
    source.addEventListener("changed", () => load());
    return () => source.close();
  }, [id, load]);

  if (error) return <p className="error">{error}</p>;
  if (!detail) return <p className="muted">Chargement…</p>;

  const [low, high] = detail.target_duration ?? [];
  const duration = detail.duration ?? null;
  const outOfTarget = duration !== null && low !== undefined && (duration < low || duration > high);
  const play = (t: number) => seek.current?.(t);

  return (
    <article className="run-page">
      <p>
        <a href="#/">← Vidéos</a>
      </p>
      <header className="page-header">
        <div>
          <h2>{detail.title || detail.topic || detail.id}</h2>
          <p className="muted">
            {detail.topic} · {formatDate(detail.created_at)} · <code>{detail.id}</code>
          </p>
        </div>
        <button onClick={() => api("/api/app/open", json("POST", { run: detail.id }))}>Ouvrir dans le Finder</button>
      </header>

      <section className="card summary">
        <p>
          Coût : <strong>{detail.cost_usd !== null && detail.cost_usd !== undefined ? formatUsd(detail.cost_usd) : "aucun appel enregistré"}</strong>
          {" · "}Durée : <strong className={outOfTarget ? "error" : ""}>{duration !== null ? `${duration.toFixed(1)} s` : "–"}</strong>
          {low !== undefined ? <span className="muted"> (cible {low}-{high} s)</span> : null}
          {detail.voice_engine ? (
            <>
              {" · "}Voix :{" "}
              {detail.voice_engine === "elevenlabs" ? (
                "ElevenLabs"
              ) : (
                <strong className="warn">voix de secours {detail.voice_engine} (ElevenLabs n'a pas été utilisé)</strong>
              )}
            </>
          ) : null}
          {detail.locked ? <span className="pill pill-busy">tâche en cours</span> : null}
        </p>
        <StepBadges steps={detail.steps ?? {}} />
        <ul className="step-details">
          {Object.entries(detail.steps ?? {})
            .filter(([, s]) => s.detail || s.error)
            .map(([name, s]) => (
              <li key={name} className={s.error ? "error" : "muted"}>
                {STEP_LABELS[name] ?? name} : {s.error ?? s.detail}
              </li>
            ))}
        </ul>
        {(detail.missing ?? []).length ? <p className="small muted">À venir : {(detail.missing ?? []).join(" · ")}</p> : null}
        {(detail.problems ?? []).map((p) => (
          <p key={p} className="small error">
            {p}
          </p>
        ))}
      </section>

      <section className="card">
        <h3>Liste de validation</h3>
        <ul className="checklist">
          {(detail.checklist ?? []).map((item) => (
            <li key={item.id}>
              <label>
                <input type="checkbox" checked={!!ticked[item.id]} onChange={() => toggle(item.id)} /> {item.label}
                {item.detail ? <span className="muted"> — {item.detail}</span> : null}
              </label>
            </li>
          ))}
        </ul>
        {detail.clips_estimate ? (
          <p className="small muted">
            Animation des {detail.clips_estimate.scenes} images clés ({detail.clips_estimate.model} via{" "}
            {detail.clips_estimate.provider}) : {detail.clips_estimate.seconds} s, ~{formatUsd(detail.clips_estimate.dollars)}
          </p>
        ) : null}
      </section>

      {detail.factcheck ? (
        <section className="card">
          <h3>
            Vérification des faits{" "}
            {detail.factcheck.false_count ? <span className="pill pill-error">{detail.factcheck.false_count} fausse(s)</span> : null}
            {detail.factcheck.doubtful_count ? <span className="pill pill-busy">{detail.factcheck.doubtful_count} douteuse(s)</span> : null}
          </h3>
          {detail.factcheck.accepted_by_user && detail.factcheck.false_count ? (
            <p className="small warn">Affirmations fausses maintenues par vous (--accept-factcheck).</p>
          ) : null}
          {detail.factcheck.outdated ? <p className="small muted">Le script a changé depuis : la vérification sera refaite au prochain « Reprendre ».</p> : null}
          <ul className="claims">
            {detail.factcheck.checks.map((c, i) => (
              <li key={i} className={`claim claim-${c.verdict}`}>
                <span className="pill">{c.verdict_label}</span> <strong>Scène {c.scene}</strong> : {c.claim}
                <div className="small">{c.explanation}</div>
                {c.correction ? <div className="small">Correction proposée : {c.correction}</div> : null}
                {(c.sources ?? []).map((s) => (
                  <div key={s.url} className="small">
                    <a href={s.url} target="_blank" rel="noreferrer">
                      {s.title}
                    </a>
                  </div>
                ))}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="card">
        <h3>Voix</h3>
        <VoicePlayer run={detail.id} detail={detail} seekRef={seek} />
      </section>

      {(detail.cast ?? []).length ? (
        <section className="card">
          <h3>Personnages</h3>
          <div className="cast">
            {(detail.cast ?? []).map((c) => (
              <figure key={c.id} className="cast-member">
                {c.image ? <img src={mediaUrl(detail.id, c.image)} alt={c.name} /> : <span className="thumb-empty">Pas encore dessiné</span>}
                <figcaption>
                  <strong>{c.name}</strong> <code>{c.id}</code>
                  {c.real_person ? <span className="pill">personne réelle</span> : null}
                  <span className={`badge badge-${c.image_kind}`}>{IMAGE_KINDS[c.image_kind ?? "missing"]}</span>
                  <div className="small muted">{c.look}</div>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      ) : null}

      <section className="card">
        <h3>Scènes</h3>
        <div className="scenes">
          {(detail.scenes ?? []).map((scene) => (
            <SceneCard key={scene.index} run={detail.id} scene={scene} onPlay={play} />
          ))}
        </div>
      </section>

      {detail.final ? (
        <section className="card">
          <h3>Vidéo finale</h3>
          <video className="final" src={mediaUrl(detail.id, detail.final)} controls preload="metadata" />
          <h4>Légende qui sera publiée</h4>
          <pre className="caption">{detail.caption}</pre>
          {(detail.published ?? []).length ? (
            <p className="small">
              Publiée :{" "}
              {(detail.published ?? []).map((p) => (
                <span key={p.platform} className="pill pill-ok">
                  {p.url ? (
                    <a href={p.url} target="_blank" rel="noreferrer">
                      {PLATFORM_LABELS[p.platform] ?? p.platform}
                    </a>
                  ) : (
                    PLATFORM_LABELS[p.platform] ?? p.platform
                  )}
                </span>
              ))}
            </p>
          ) : null}
        </section>
      ) : null}
    </article>
  );
}
