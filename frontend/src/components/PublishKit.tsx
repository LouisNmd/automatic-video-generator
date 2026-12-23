import { Notice } from "../ui/Notice";
import { useCallback, useEffect, useState } from "react";
import { api, json, mediaUrl, type PlatformKit, type PublishKit as Kit } from "../api/client";
import { Button } from "../ui/Button";
import { Checkbox, TextInput } from "../ui/inputs";
import { Disclosure } from "../ui/Disclosure";
import { Badge } from "../ui/Badge";

interface Done {
  ok: boolean;
  done: boolean;
  detail: string;
}

/** Copy through the app (``pbcopy``), then the browser's clipboard, then the old ``execCommand`` way. */
export async function copyText(text: string): Promise<boolean> {
  try {
    const answer = await api<Done>("/api/clipboard", json("POST", { text }));
    if (answer.done) return true;
  } catch {
    /* fall back to the browser */
  }
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall back to execCommand */
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    return typeof document.execCommand === "function" && document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

export function CopyButton({ text, label = "Copier" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <Button
      onClick={async () => {
        setState((await copyText(text)) ? "copied" : "failed");
        window.setTimeout(() => setState("idle"), 2500);
      }}
    >
      {state === "copied" ? "Copié ✓" : state === "failed" ? "Copie impossible : sélectionnez le texte" : label}
    </Button>
  );
}

const MEASURED = ["youtube", "instagram"];

/** The ticks of the reminders live in this browser only, for this video: nothing is written in the run. */
function useReminders(run: string, platform: string) {
  const key = `reminders:${run}:${platform}`;
  const [checked, setChecked] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(window.localStorage.getItem(key) ?? "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });
  const toggle = (id: string, on: boolean) =>
    setChecked((current) => {
      const next = { ...current, [id]: on };
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* storage unavailable: kept in memory */
      }
      return next;
    });
  return [checked, toggle] as const;
}

/** « Publiée le 14/12 » from the ISO time the server recorded (empty: just « Publiée »). */
function publishedOn(at: string | null | undefined): string {
  return at && at.length >= 10 ? `Publiée le ${at.slice(8, 10)}/${at.slice(5, 7)}` : "Publiée";
}

function PlatformCard({
  run,
  platform,
  onKit,
  onError,
}: {
  run: string;
  platform: PlatformKit;
  onKit: (kit: Kit) => void;
  onError: (message: string) => void;
}) {
  const [link, setLink] = useState("");
  const [linkError, setLinkError] = useState<string | null>(null);
  const [checked, toggle] = useReminders(run, platform.platform);
  const base = `/api/runs/${encodeURIComponent(run)}/published/${platform.platform}`;
  const openUrl = (url: string) =>
    api<Done>("/api/open-url", json("POST", { url, run })).then(
      (answer) => {
        if (!answer.done) onError(answer.detail);
      },
      (e: Error) => onError(e.message),
    );
  const published = platform.published;
  const texts = (
    <>
      {(platform.texts ?? []).map((t) => (
        <div key={t.id} className="kit-text">
          <div className="kit-text-head">
            <strong>{t.label}</strong>
            <span className={t.limit !== null && t.limit !== undefined && t.length > t.limit ? "warning small" : "muted small"}>
              {t.length}
              {t.limit ? ` / ${t.limit}` : ""} caractères
            </span>
            <CopyButton text={t.text} />
          </div>
          <pre className="caption">{t.text}</pre>
        </div>
      ))}
      {(platform.warnings ?? []).map((w) => (
        <Notice tone="attention" key={w} className="small">
          {w}
        </Notice>
      ))}
    </>
  );
  return (
    <div className="card platform-kit" data-platform={platform.platform}>
      <h4>{platform.label}</h4>
      {published ? (
        // A published platform folds: the date, the link, « Annuler »; the texts stay one click away.
        <>
          <p className="small">
            <Badge tone="ok">{publishedOn(published.at)}</Badge>{" "}
            {published.url ? (
              <a
                href={published.url}
                onClick={(e) => {
                  e.preventDefault();
                  void openUrl(published.url ?? "");
                }}
              >
                Voir la vidéo publiée
              </a>
            ) : null}{" "}
            <Button
              onClick={() => api<Kit>(base, { method: "DELETE" }).then(onKit, (e: Error) => onError(e.message))}
            >
              Annuler
            </Button>
          </p>
          {MEASURED.includes(platform.platform) ? (
            <p className="small">
              <a href={`#/resultats/${encodeURIComponent(run)}`}>Voir les résultats</a>
            </p>
          ) : (
            <p className="muted small">TikTok n'est pas mesuré.</p>
          )}
          <Disclosure title="Voir les textes" summaryProps={{ "className": "small" }}>
            {texts}
          </Disclosure>
        </>
      ) : (
        <>
          <h5>1. Textes à copier</h5>
          {texts}
          <h5>2. Avant l'envoi</h5>
          <ul className="reminders">
            {(platform.reminders ?? []).map((r) => (
              <li key={r.id}>
                <label>
                  <Checkbox checked={!!checked[r.id]} onChange={(e) => toggle(r.id, e.target.checked)} /> {r.text}
                </label>
              </li>
            ))}
          </ul>
          <h5>3. Envoi</h5>
          <div className="actions">
            <Button onClick={() => openUrl(platform.upload_url)}>
              Ouvrir la page d'envoi
            </Button>
          </div>
          <p className="muted small">{platform.upload_hint}</p>
          <h5>4. Une fois publiée</h5>
          <div className="actions">
            <label>
              Lien de la publication (facultatif){" "}
              <TextInput
                type="url"
                value={link}
                placeholder="https://…"
                aria-invalid={linkError ? true : undefined}
                onChange={(e) => {
                  setLink(e.target.value);
                  setLinkError(null);
                }}
              />
            </label>
            <Button
              onClick={() =>
                api<Kit>(base, json("POST", { url: link })).then(
                  (kit) => {
                    setLink("");
                    setLinkError(null);
                    onKit(kit);
                  },
                  (e: Error) => setLinkError(e.message),
                )
              }
            >
              C'est publié
            </Button>
          </div>
          {linkError ? (
            <p className="error small" role="alert">
              {linkError}
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}

/**
 * Assisted publication (#121, #232): nothing is sent by the app. At the top the video, the cover and the progress; then
 * one column per platform, in the order of the work: the texts to copy, the reminders of the form, the upload page,
 * and « C'est publié » once Louis has posted the video himself.
 */
export function PublishKit({
  run,
  onChange,
  revision,
  children,
}: {
  run: string;
  onChange?: () => void;
  /** Changes when the texts were saved: the columns are read again. */
  revision?: string;
  /** Shown above the columns: the editor of the texts (#407). */
  children?: React.ReactNode;
}) {
  const [kit, setKit] = useState<Kit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const url = `/api/runs/${encodeURIComponent(run)}/publish`;

  useEffect(() => {
    api<Kit>(url).then(setKit, (e: Error) => setError(e.message));
  }, [url, revision]);

  const update = useCallback(
    (next: Kit) => {
      setKit(next);
      setError(null);
      onChange?.();
    },
    [onChange],
  );

  if (error && !kit) return <p className="error small">{error}</p>;
  if (!kit) return <p className="muted small">Chargement…</p>;
  if (!kit.ready) return <p className="muted small">{kit.blocker}</p>;
  const cover = {
    scene: kit.cover?.scene ?? null,
    default_scene: kit.cover?.default_scene ?? null,
    candidates: kit.cover?.candidates ?? [],
    exported: kit.cover?.exported ?? null,
  };
  const platforms = kit.platforms ?? [];
  const done = platforms.filter((p) => p.published).length;
  const chosen = cover.candidates.find((c) => c.scene === cover.scene);
  const reveal = (file: "final" | "cover") =>
    api<Done>(`/api/runs/${encodeURIComponent(run)}/reveal`, json("POST", { file })).then(
      (a) => {
        if (!a.done) setError(a.detail);
      },
      (e: Error) => setError(e.message),
    );
  return (
    <div className="publish-kit">
      <div className="publish-top">
        {kit.video ? <video className="final small-video" src={mediaUrl(run, kit.video)} controls preload="metadata" /> : null}
        <div className="publish-top-main">
          <h4>Publier à la main</h4>
          <p className="muted small">
            L'application ne publie rien : copiez les textes, ouvrez la page d'envoi de la plateforme et déposez la
            vidéo. Puis cliquez sur « C'est publié ».
          </p>
          <p className="small" aria-live="polite">
            <strong>
              {done} sur {platforms.length} {done > 1 ? "faites" : "faite"}
            </strong>
          </p>
          <div className="actions">
            <Button onClick={() => void reveal("final")}>
              Afficher la vidéo dans le Finder
            </Button>
            {cover.exported ? (
              <Button onClick={() => void reveal("cover")}>
                Afficher la couverture dans le Finder
              </Button>
            ) : null}
          </div>
        </div>
        {cover.candidates.length ? (
          <div className="cover-picker">
            <strong>Couverture</strong>{" "}
            <span className="muted small">
              {chosen ? `Scène ${chosen.scene + 1}` : `Proposée : la scène ${cover.default_scene === null ? "—" : (cover.default_scene ?? 0) + 1}`}
            </span>
            <div className="cover-list">
              {cover.candidates.map((c) => (
                <Button
                  key={c.scene}
                  className={c.scene === cover.scene ? "cover-choice selected" : "cover-choice"}
                  aria-pressed={c.scene === cover.scene}
                  title={c.text}
                  onClick={() =>
                    api<Kit>(`/api/runs/${encodeURIComponent(run)}/cover`, json("PUT", { scene: c.scene })).then(
                      update,
                      (e: Error) => setError(e.message),
                    )
                  }
                >
                  {c.image ? <img src={mediaUrl(run, c.image)} alt={`Scène ${c.scene + 1}`} height={64} /> : null}
                  <span className="small">{c.scene + 1}</span>
                </Button>
              ))}
            </div>
            <p className="muted small">
              {cover.exported ? "Couverture 1080×1920 prête." : "Cliquez sur une image pour l'exporter en 1080×1920."}
            </p>
          </div>
        ) : null}
      </div>
      {error ? (
        <p className="error small" role="alert">
          {error}
        </p>
      ) : null}
      {children}
      <div className="platform-kits">
        {platforms.map((p) => (
          <PlatformCard key={p.platform} run={run} platform={p} onKit={update} onError={setError} />
        ))}
      </div>
    </div>
  );
}
