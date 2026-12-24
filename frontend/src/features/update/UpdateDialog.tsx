import { useEffect, useState } from "react";
import { api, json, type UpdateProgress, type UpdateView } from "../../api/client";
import { confirmLeaveAll } from "../../shared/drafts";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";

export const RELEASES = "https://github.com/LouisNmd/automatic-video-generator/releases/latest";

export const megabytes = (bytes: number) => `${Math.round(bytes / 1_000_000)} Mo`;

/** The manual download, always offered: the way out of every failure. */
export function ManualLink({ url }: { url?: string | null }) {
  return (
    <a href={url ?? RELEASES} target="_blank" rel="noreferrer">
      Télécharger à la main
    </a>
  );
}

/**
 * The version offered, its notes, then download, check and exchange (#366). One click on « Mettre à jour » does the
 * rest; the app closes and opens again.
 */
export function UpdateDialog({ update, onClose, poll = 500 }: { update: UpdateView; onClose: () => void; poll?: number }) {
  const [progress, setProgress] = useState<UpdateProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const phase = progress?.phase ?? "idle";

  const install = async () => {
    setError(null);
    if (!(await confirmLeaveAll())) return;
    try {
      await api<UpdateView>("/api/update/install", json("POST", {}));
      setClosing(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const start = async () => {
    setError(null);
    if (!(await confirmLeaveAll())) return;
    try {
      const view = await api<UpdateView>("/api/update/download", json("POST", {}));
      setProgress(view.progress ?? null);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const cancel = async () => {
    await api<UpdateView>("/api/update/cancel", json("POST", {})).catch((e: Error) => setError(e.message));
    setProgress(null);
  };

  useEffect(() => {
    if (phase !== "downloading" && phase !== "checking") return;
    const timer = window.setTimeout(() => {
      api<UpdateProgress>("/api/update/progress").then(
        (next) => {
          setProgress(next);
          if (next.phase === "ready") void install();
          if (next.phase === "error") setError(next.error ?? "Téléchargement impossible.");
        },
        (e: Error) => setError(e.message),
      );
    }, poll);
    return () => window.clearTimeout(timer);
  });

  const busy = phase === "downloading" || phase === "checking";
  return (
    <Dialog label="Mise à jour" onClose={closing ? undefined : busy ? () => cancel() : onClose}>
        <h3>
          Version {update.current} → {update.latest}
        </h3>
        <p className="small muted">
          {update.size ? `Téléchargement de ${megabytes(update.size)}. ` : ""}
          Vos vidéos, réglages et clés sont conservés.
        </p>
        {update.untested ? <p className="warn">Cette version est « non testée » : elle n'a pas passé les tests de l'app.</p> : null}
        <pre className="notes">{update.notes || "Pas de notes pour cette version."}</pre>
        {!update.can_install ? <p className="warn">{update.reason}</p> : null}
        {busy ? (
          <p role="status">
            <progress value={progress?.received ?? 0} max={progress?.total || 1} />{" "}
            {phase === "checking"
              ? "Vérification…"
              : `${megabytes(progress?.received ?? 0)} sur ${megabytes(progress?.total ?? 0)}`}
          </p>
        ) : null}
        {closing ? <p role="status">L'app va se fermer et se rouvrir.</p> : null}
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : null}
        <p className="small">
          <ManualLink url={update.url} />
        </p>
        {closing ? null : (
          <div className="actions end">
            {busy ? (
              <Button onClick={() => cancel()}>Annuler</Button>
            ) : (
              <>
                <Button onClick={onClose}>Plus tard</Button>
                {update.can_install ? (
                  <Button variant="primary" onClick={() => (phase === "ready" ? install() : start())}>
                    Mettre à jour
                  </Button>
                ) : null}
              </>
            )}
          </div>
        )}
    </Dialog>
  );
}
