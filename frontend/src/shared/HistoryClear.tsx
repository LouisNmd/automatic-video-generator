import { useCallback, useEffect, useState } from "react";
import { ApiError, type Schemas } from "../api/client";
import { useConfirmText } from "./Confirm";
import { Button } from "../ui/Button";
import { clearImageHistory, imageHistory } from "../api/images";

type Usage = Schemas["Usage"];
type Cleared = Schemas["HistoryCleared"];

interface Props {
  run: string;
  /** One image (a scene or a character); absent = every image of the video. */
  scope?: { kind: "scene" | "cast"; name: string };
  busy: boolean;
  /** Changes when the run was reloaded: the figures are read again. */
  refresh: unknown;
  onDone: () => void;
  onError: (message: string) => void;
}

/** « 1,5 Mo » from a size in bytes: only the display, the server decided what is counted. */
const megabytes = (bytes: number) => `${(bytes / 1_000_000).toFixed(1).replace(".", ",")} Mo`;

/**
 * Delete the old versions of the images for good (#256). The only deletion of the history: the count and the size come
 * from the server, and nothing is sent as « confirmed » before the person agreed to the sentence the server wrote.
 */
export function HistoryClear({ run, scope, busy, refresh, onDone, onError }: Props) {
  const confirmText = useConfirmText();
  const [usage, setUsage] = useState<Usage | null>(null);
  const kind = scope?.kind;
  const name = scope?.name;
  

  useEffect(() => {
    let alive = true;
    imageHistory<Usage>(run)
      .then((u) => alive && setUsage(u))
      .catch(() => alive && setUsage(null));
    return () => {
      alive = false;
    };
  }, [run, refresh]);

  const mine = scope
    ? (usage?.places ?? []).filter((p) => p.kind === scope.kind && p.name === scope.name)
    : (usage?.places ?? []);
  const versions = mine.reduce((n, p) => n + p.versions, 0);
  const bytes = mine.reduce((n, p) => n + p.bytes, 0);
  const unlisted = scope ? 0 : (usage?.unlisted_files ?? 0);

  const clear = useCallback(async () => {
    const target = kind !== undefined && name !== undefined ? { kind, name } : undefined;
    try {
      await clearImageHistory<Cleared>(run, target, false);
      onDone(); // never reached: the server asks for a confirmation first
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 409 || !e.body.usage) {
        onError((e as Error).message);
        return;
      }
      const ok = await confirmText("Supprimer les anciennes images", e.message, "Supprimer définitivement");
      if (!ok) return;
      try {
        await clearImageHistory<Cleared>(run, target, true);
        onDone();
      } catch (e2) {
        onError((e2 as Error).message);
      }
    }
  }, [run, kind, name, confirmText, onDone, onError]);

  const label = scope
    ? "Supprimer les anciennes versions de cette image"
    : `Vider l'historique des images (${versions} version${versions > 1 ? "s" : ""}, ${megabytes(bytes)})`;
  return (
    <div className="history-clear">
      <Button size="small" disabled={busy || versions === 0} onClick={() => clear()}>
        {label}
      </Button>
      {versions === 0 && !scope ? (
        <p className="small muted">Aucune ancienne image à supprimer : une image remplacée est gardée ici.</p>
      ) : null}
      {versions > 0 ? (
        <p className="small muted">
          Sans retour possible : les images actuelles ne changent pas.
          {unlisted > 0
            ? ` ${unlisted} autre${unlisted > 1 ? "s" : ""} fichier${unlisted > 1 ? "s" : ""} déplacé${unlisted > 1 ? "s" : ""} avant l'historique ne seront pas supprimés.`
            : ""}
        </p>
      ) : null}
    </div>
  );
}
