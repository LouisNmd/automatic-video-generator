import { useCallback, useEffect, useState } from "react";
import { api, json, mediaUrl, type PlatformKit, type PublishKit as Kit } from "../api/client";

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

function CopyButton({ text, label = "Copier" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <button
      type="button"
      onClick={async () => {
        setState((await copyText(text)) ? "copied" : "failed");
        window.setTimeout(() => setState("idle"), 2500);
      }}
    >
      {state === "copied" ? "Copié ✓" : state === "failed" ? "Copie impossible : sélectionnez le texte" : label}
    </button>
  );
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
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const base = `/api/runs/${encodeURIComponent(run)}/published/${platform.platform}`;
  const openUrl = (url: string) =>
    api<Done>("/api/open-url", json("POST", { url, run })).then(
      (answer) => {
        if (!answer.done) onError(answer.detail);
      },
      (e: Error) => onError(e.message),
    );
  const published = platform.published;
  return (
    <div className="card platform-kit" data-platform={platform.platform}>
      <h4>{platform.label}</h4>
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
        <p key={w} className="warning small" role="status">
          {w}
        </p>
      ))}
      <div className="actions">
        <button
          type="button"
          onClick={() =>
            api<Done>(`/api/runs/${encodeURIComponent(run)}/reveal`, json("POST", { file: "final" })).then(
              (a) => {
                if (!a.done) onError(a.detail);
              },
              (e: Error) => onError(e.message),
            )
          }
        >
          Afficher dans le Finder
        </button>
        <button type="button" className="primary" onClick={() => openUrl(platform.upload_url)}>
          Ouvrir la page d'envoi
        </button>
      </div>
      <p className="muted small">{platform.upload_hint}</p>
      <ul className="reminders">
        {(platform.reminders ?? []).map((r) => (
          <li key={r.id}>
            <label>
              <input
                type="checkbox"
                checked={!!checked[r.id]}
                onChange={(e) => setChecked({ ...checked, [r.id]: e.target.checked })}
              />{" "}
              {r.text}
            </label>
          </li>
        ))}
      </ul>
      {published ? (
        <p className="small">
          <span className="pill pill-ok">Publiée</span>{" "}
          {published.url ? (
            <a
              href={published.url}
              onClick={(e) => {
                e.preventDefault();
                void openUrl(published.url ?? "");
              }}
            >
              {published.url}
            </a>
          ) : null}{" "}
          <button
            type="button"
            onClick={() =>
              api<Kit>(base, { method: "DELETE" }).then(onKit, (e: Error) => onError(e.message))
            }
          >
            Annuler
          </button>
        </p>
      ) : (
        <div className="actions">
          <label>
            Lien de la publication (facultatif){" "}
            <input type="url" value={link} placeholder="https://…" onChange={(e) => setLink(e.target.value)} />
          </label>
          <button
            type="button"
            onClick={() =>
              api<Kit>(base, json("POST", { url: link })).then(
                (kit) => {
                  setLink("");
                  onKit(kit);
                },
                (e: Error) => onError(e.message),
              )
            }
          >
            Marquer comme publiée
          </button>
        </div>
      )}
    </div>
  );
}

/**
 * Assisted publication (#121): nothing is sent by the app. For each platform, the texts to copy, the page to open,
 * a short reminder list (never blocking) and « Marquer comme publiée » once Louis has posted the video himself.
 */
export function PublishKit({ run, onChange }: { run: string; onChange?: () => void }) {
  const [kit, setKit] = useState<Kit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const url = `/api/runs/${encodeURIComponent(run)}/publish`;

  useEffect(() => {
    api<Kit>(url).then(setKit, (e: Error) => setError(e.message));
  }, [url]);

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
  return (
    <div className="publish-kit">
      <h4>Publier à la main</h4>
      <p className="muted small">
        L'application ne publie rien : copiez les textes, ouvrez la page d'envoi de la plateforme et déposez la
        vidéo. Puis cliquez sur « Marquer comme publiée ».
      </p>
      {error ? (
        <p className="error small" role="alert">
          {error}
        </p>
      ) : null}
      {cover.candidates.length ? (
        <div className="cover-picker">
          <strong>Couverture</strong>{" "}
          <span className="muted small">
            Proposée : la scène {cover.default_scene === null ? "—" : (cover.default_scene ?? 0) + 1} (un personnage en gros
            plan quand il y en a un).
          </span>
          <div className="cover-list">
            {cover.candidates.map((c) => (
              <button
                type="button"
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
                {c.image ? <img src={mediaUrl(run, c.image)} alt={`Scène ${c.scene + 1}`} height={96} /> : null}
                <span className="small">{c.scene + 1}</span>
              </button>
            ))}
          </div>
          {cover.exported ? (
            <p className="small">
              Couverture 1080×1920 prête.{" "}
              <button
                type="button"
                onClick={() =>
                  api<Done>(`/api/runs/${encodeURIComponent(run)}/reveal`, json("POST", { file: "cover" })).catch(
                    (e: Error) => setError(e.message),
                  )
                }
              >
                Afficher la couverture dans le Finder
              </button>
            </p>
          ) : (
            <p className="muted small">Cliquez sur une image pour l'exporter en 1080×1920.</p>
          )}
        </div>
      ) : null}
      <div className="platform-kits">
        {(kit.platforms ?? []).map((p) => (
          <PlatformCard key={p.platform} run={run} platform={p} onKit={update} onError={setError} />
        ))}
      </div>
    </div>
  );
}
