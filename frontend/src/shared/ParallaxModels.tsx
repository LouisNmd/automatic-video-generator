import { useEffect, useState } from "react";
import { api, json } from "../api/client";
import type { components } from "../api/schema";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Panel } from "../ui/Panel";
import { megabytes } from "../features/update/UpdateDialog";

export type ModelsView = components["schemas"]["ModelsView"];

const LATER = "parallax-models-later";

function postponed(): boolean {
  try {
    return window.sessionStorage.getItem(LATER) === "1";
  } catch {
    return false;
  }
}

function postpone() {
  try {
    window.sessionStorage.setItem(LATER, "1");
  } catch {
    // The window will simply be offered again.
  }
}

/** The download of the two models of the parallax (#422): nothing leaves without the click on « Télécharger ». */
export function ModelsDialog({ onClose, onReady, poll = 500 }: { onClose: () => void; onReady: () => void; poll?: number }) {
  const [view, setView] = useState<ModelsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const phase = view?.progress.phase ?? "idle";
  const busy = phase === "downloading" || phase === "checking";

  const ask = async (path: string, body?: object) => {
    setError(null);
    try {
      const next = await api<ModelsView>(path, body ? json("POST", body) : undefined);
      setView(next);
      if (next.ready) onReady();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  useEffect(() => {
    api<ModelsView>("/api/models").then(setView, (e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(() => void ask("/api/models"), poll);
    return () => window.clearTimeout(timer);
  });

  const message = error ?? view?.progress.error;
  return (
    <Dialog label="Outils de parallaxe" onClose={onClose}>
      <h3>Télécharger les outils de parallaxe</h3>
      {view?.ready ? (
        <p role="status">Les outils sont prêts : les scènes 2D ont maintenant de la profondeur.</p>
      ) : (
        <p>
          Environ {megabytes(view?.missing || 245_000_000)}, une seule fois. Ils restent sur ce Mac, même après les mises à
          jour ; rien n'est envoyé. Sans eux, la caméra reste à plat.
        </p>
      )}
      <p className="small muted">MiDaS (licence MIT) et anime-segmentation (licence Apache 2.0), depuis GitHub.</p>
      {busy && view ? (
        <p role="status">
          <progress value={view.progress.received} max={view.progress.total || 1} /> {megabytes(view.progress.received)} sur{" "}
          {megabytes(view.progress.total)}
        </p>
      ) : null}
      {message ? (
        <p className="error" role="alert">
          {message}
        </p>
      ) : null}
      <div className="actions end">
        {view?.ready ? (
          <Button variant="primary" onClick={onClose}>
            Fermer
          </Button>
        ) : busy ? (
          <Button onClick={() => ask("/api/models/cancel", {})}>Annuler</Button>
        ) : (
          <>
            <Button onClick={onClose}>Plus tard</Button>
            <Button variant="primary" onClick={() => ask("/api/models/download", {})}>
              Télécharger
            </Button>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** Where a 2D scene wants depth and the models are missing: the window once by session, then a button. */
export function ModelsOffer({
  offer,
  onReady,
  text = "Sans les outils de parallaxe, la caméra des scènes 2D reste à plat.",
}: {
  offer: boolean;
  onReady: () => void;
  text?: string;
}) {
  const [open, setOpen] = useState(() => offer && !postponed());
  const close = () => {
    postpone();
    setOpen(false);
  };
  return (
    <>
      <p className="small muted">
        {text}{" "}
        <Button onClick={() => setOpen(true)}>Télécharger les outils de parallaxe</Button>
      </p>
      {open ? <ModelsDialog onClose={close} onReady={onReady} /> : null}
    </>
  );
}

/** The button of the settings page: there, or ready. */
export function ModelsSection() {
  const [view, setView] = useState<ModelsView | null>(null);
  const [open, setOpen] = useState(false);
  const load = () => void api<ModelsView>("/api/models").then(setView, () => setView(null));
  useEffect(load, []);
  if (!view) return null;
  return (
    <Panel title="Outils de parallaxe" level={3}>
      {view.ready ? (
        <p>Installés : les scènes 2D peuvent avoir de la profondeur.</p>
      ) : (
        <>
          <p>Pas encore téléchargés ({megabytes(view.missing)}) : la caméra des scènes 2D reste à plat.</p>
          <Button onClick={() => setOpen(true)}>Télécharger les outils de parallaxe</Button>
        </>
      )}
      {open ? (
        <ModelsDialog
          onClose={() => {
            setOpen(false);
            load();
          }}
          onReady={load}
        />
      ) : null}
    </Panel>
  );
}
