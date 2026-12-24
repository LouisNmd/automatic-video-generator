import { useEffect, useState } from "react";
import { api, json, type UpdateView } from "../api/client";
import { useConfirmText } from "../components/Confirm";
import { confirmLeaveAll } from "../components/drafts";
import { ManualLink, megabytes, UpdateDialog } from "../components/UpdateDialog";
import { Button } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { Panel } from "../ui/Panel";

/** Settings: look for a new version on demand, or go back to the one kept (#366). */
export function UpdateSection() {
  const askText = useConfirmText();
  const [update, setUpdate] = useState<UpdateView | null>(null);
  const [checked, setChecked] = useState(false);
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<UpdateView>("/api/update").then(setUpdate, (e: Error) => setError(e.message));
  }, []);

  const check = async () => {
    setError(null);
    setChecked(false);
    try {
      setUpdate(await api<UpdateView>("/api/update/check", json("POST", {})));
      setChecked(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const rollback = async (version: string) => {
    setError(null);
    const ok = await askText(
      "Revenir à la version précédente ?",
      `La version ${version} remplacera la version actuelle. L'app va se fermer et se rouvrir ; vos réglages actuels sont gardés.`,
      "Revenir",
    );
    if (!ok || !(await confirmLeaveAll())) return;
    try {
      await api<UpdateView>("/api/update/rollback", json("POST", {}));
      setMessage("L'app va se fermer et se rouvrir.");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Panel title="Mise à jour de l'app" level={3}>
      {update ? <p className="small muted">Version actuelle : {update.current}</p> : null}
      {!update && !error ? <Spinner>Chargement…</Spinner> : null}
      <div className="actions">
        <Button onClick={() => check()}>Rechercher une mise à jour</Button>
        {update?.available ? (
          <Button variant="primary" onClick={() => setOpen(true)}>
            Voir la version {update.latest}
          </Button>
        ) : null}
        {update?.previous_version ? (
          <Button onClick={() => rollback(update.previous_version!)}>
            Revenir à la version précédente ({update.previous_version}, {megabytes(update.previous_size ?? 0)})
          </Button>
        ) : null}
      </div>
      {checked && update && !update.available ? (
        <p className="small" role="status">
          {update.error ?? "Vous avez la dernière version."}
        </p>
      ) : null}
      {message ? <p role="status">{message}</p> : null}
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <p className="small">
        <ManualLink url={update?.url} />
      </p>
      {open && update ? <UpdateDialog update={update} onClose={() => setOpen(false)} /> : null}
    </Panel>
  );
}
