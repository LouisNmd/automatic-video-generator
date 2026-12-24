import { useEffect, useState } from "react";
import { api, json, type UpdateView } from "../../api/client";
import { ManualLink, UpdateDialog } from "./UpdateDialog";
import { Button, LinkButton } from "../../ui/Button";
import { Notice } from "../../ui/Notice";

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
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<UpdateView>("/api/update").then(setUpdate, () => setUpdate(null));
  }, []);
  if (!update) return null;
  const last = update.last;
  const failed = update.failed_version && update.failed_version === update.latest;
  return (
    <>
      {error ? <p className="error small" role="alert">{error}</p> : null}
      {last ? (
        <Notice tone="attention">
          {outcomeText(last)}{" "}
          {last.outcome === "refused" ? <ManualLink url={update.url} /> : null}{" "}
          <LinkButton
            onClick={() => api<UpdateView>("/api/update/dismiss", json("POST", {})).then(setUpdate, (e: Error) => setError(e.message))}
          >
            Fermer
          </LinkButton>
        </Notice>
      ) : null}
      {update.available ? (
        <Notice tone="attention">
          {failed ? (
            <>
              La version <strong>{update.latest}</strong> n'a pas démarré sur ce Mac.{" "}
              <Button onClick={() => setOpen(true)}>Réessayer</Button>
            </>
          ) : (
            <>
              Version <strong>{update.latest}</strong> disponible (vous avez {update.current}).{" "}
              <Button onClick={() => setOpen(true)}>Voir et mettre à jour</Button>
            </>
          )}{" "}
          <ManualLink url={update.url} />
        </Notice>
      ) : null}
      {open ? <UpdateDialog update={update} onClose={() => setOpen(false)} /> : null}
    </>
  );
}
