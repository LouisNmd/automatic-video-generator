import { useState } from "react";
import { api, json, type KeychainState } from "../../api/client";
import { Button } from "../../ui/Button";
import { Notice } from "../../ui/Notice";

/** Shown before macOS asks for the password of the Mac (#419): once for each version. */
export function KeychainNotice({ state, onDone }: { state: KeychainState; onDone: () => void }) {
  const [current, setCurrent] = useState(state);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  const unlock = () => {
    setBusy(true);
    setFailure(null);
    return api<KeychainState>("/api/keychain/unlock", json("POST", {})).then(
      (next) => {
        setBusy(false);
        setCurrent(next);
        if (!next.error) onDone();
      },
      (e: Error) => {
        setBusy(false);
        setFailure(e.message);
      },
    );
  };

  const problem = failure ?? current.error;
  return (
    <main className="center onboarding">
      <h1>Vos clés sont dans le trousseau</h1>
      {current.old_entries > 0 ? (
        <p>
          macOS va vous demander le mot de passe de votre Mac <strong>une fois par ancienne clé</strong> (
          {current.old_entries} en tout), pour la dernière fois : elles sont regroupées en une seule. Ensuite, une seule
          demande à chaque nouvelle version.
        </p>
      ) : (
        <p>
          macOS va vous demander le mot de passe de votre Mac, <strong>une fois pour cette version</strong>.
        </p>
      )}
      <p>Choisissez « Toujours autoriser ». L'application ne voit ni n'enregistre ce mot de passe.</p>
      {problem ? <Notice tone="error">{problem}</Notice> : null}
      <div className="actions">
        <Button variant="primary" disabled={busy} onClick={unlock}>
          {problem ? "Réessayer" : "Continuer"}
        </Button>
        {problem ? (
          <Button disabled={busy} onClick={onDone}>
            Ouvrir sans les clés
          </Button>
        ) : null}
      </div>
    </main>
  );
}
