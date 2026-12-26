import { useEffect, useState } from "react";
import type { components } from "../api/schema";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Panel } from "../ui/Panel";
import { megabytes } from "../format";
import { cancelModels, downloadModels, modelsState } from "../api/app";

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

  const ask = async (call: () => Promise<ModelsView>) => {
    setError(null);
    try {
      const next = await call();
      setView(next);
      if (next.ready) onReady();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  useEffect(() => {
    modelsState().then(setView, (e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(() => void ask(modelsState), poll);
    return () => window.clearTimeout(timer);
  });

  const message = error ?? view?.progress.error;
  return (
    <Dialog label="Outils d'image" onClose={onClose}>
      <h3>Télécharger les outils d'image</h3>
      {view?.ready ? (
        <p role="status">Les outils sont prêts : la lueur des flammes et le contour des miniatures sont disponibles.</p>
      ) : (
        <p>
          Environ {megabytes(view?.missing || 245_000_000)}, une seule fois. Ils restent sur ce Mac, même après les mises à
          jour ; rien n'est envoyé. Sans eux, la miniature n'a pas de contour blanc.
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
          <Button onClick={() => ask(cancelModels)}>Annuler</Button>
        ) : (
          <>
            <Button onClick={onClose}>Plus tard</Button>
            <Button variant="primary" onClick={() => ask(downloadModels)}>
              Télécharger
            </Button>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** Where the tools are wanted and missing: the window once by session, then a button. */
export function ModelsOffer({
  offer,
  onReady,
  text,
}: {
  offer: boolean;
  onReady: () => void;
  text: string;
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
        <Button onClick={() => setOpen(true)}>Télécharger les outils d'image</Button>
      </p>
      {open ? <ModelsDialog onClose={close} onReady={onReady} /> : null}
    </>
  );
}

/** The button of the settings page: there, or ready. */
export function ModelsSection() {
  const [view, setView] = useState<ModelsView | null>(null);
  const [open, setOpen] = useState(false);
  const load = () => void modelsState().then(setView, () => setView(null));
  useEffect(load, []);
  if (!view) return null;
  return (
    <Panel title="Outils d'image" level={3}>
      {view.ready ? (
        <p>Installés : lueur des flammes et contour des miniatures disponibles.</p>
      ) : (
        <>
          <p>Pas encore téléchargés ({megabytes(view.missing)}) : la miniature n'a pas de contour blanc.</p>
          <Button onClick={() => setOpen(true)}>Télécharger les outils d'image</Button>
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
