import { useEffect, useState } from "react";
import { api, json, type UpdateView } from "../api/client";
import { ManualLink, UpdateDialog } from "./UpdateDialog";

/** What the last update gave, in words. */
export function outcomeText({ outcome, version, previous }: NonNullable<UpdateView["last"]>): string {
  switch (outcome) {
    case "updated":
      return `Mise à jour vers ${version} réussie.`;
    case "restored":
      return `Vous êtes revenu à la version ${version}.`;
    case "rolled_back":
      return `La version ${version} n'a pas démarré, vous êtes revenu à ${previous}.`;
    case "refused":
      return `macOS a refusé de remplacer l'app (Réglages Système › Confidentialité et sécurité › Gestion des apps) : la version ${previous} est intacte.`;
    case "aborted":
      return "L'app ne s'est pas fermée à temps : rien n'a changé.";
  }
}

/** New version available, or what the last update gave (#366). Nothing is installed without a click. */
export function UpdateBanner() {
  const [update, setUpdate] = useState<UpdateView | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    api<UpdateView>("/api/update").then(setUpdate, () => setUpdate(null));
  }, []);
  if (!update) return null;
  const last = update.last;
  const failed = update.failed_version && update.failed_version === update.latest;
  return (
    <>
      {last ? (
        <div className="banner" role="status">
          {outcomeText(last)}{" "}
          {last.outcome === "refused" ? <ManualLink url={update.url} /> : null}{" "}
          <button
            className="link"
            onClick={() => void api<UpdateView>("/api/update/dismiss", json("POST", {})).then(setUpdate)}
          >
            Fermer
          </button>
        </div>
      ) : null}
      {update.available ? (
        <div className="banner" role="status">
          {failed ? (
            <>
              La version <strong>{update.latest}</strong> n'a pas démarré sur ce Mac.{" "}
              <button onClick={() => setOpen(true)}>Réessayer</button>
            </>
          ) : (
            <>
              Version <strong>{update.latest}</strong> disponible (vous avez {update.current}).{" "}
              <button onClick={() => setOpen(true)}>Voir et mettre à jour</button>
            </>
          )}{" "}
          <ManualLink url={update.url} />
        </div>
      ) : null}
      {open ? <UpdateDialog update={update} onClose={() => setOpen(false)} /> : null}
    </>
  );
}
