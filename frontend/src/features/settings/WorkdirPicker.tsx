import { useState } from "react";
import { api, json, type AppInfo } from "../../api/client";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";

/** Choose the working folder: native picker in the window, or a typed path (browser mode). */
export function WorkdirPicker({ info, onChange }: { info: AppInfo; onChange: (info: AppInfo) => void }) {
  const [path, setPath] = useState(info.workdir ?? info.default_workdir);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async (value: string) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await api<AppInfo>("/api/app/workdir", json("PUT", { path: value })));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const pick = async () => {
    try {
      const picked = await api<{ path: string | null }>("/api/app/workdir/pick", { method: "POST" });
      if (picked.path) {
        setPath(picked.path);
        await save(picked.path);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="workdir">
      <label htmlFor="workdir-path">Dossier de travail</label>
      <div className="row">
        <TextInput id="workdir-path" value={path} onChange={(e) => setPath(e.target.value)} spellCheck={false} />
        {info.can_pick_folder ? (
          <Button onClick={pick} disabled={busy}>
            Choisir…
          </Button>
        ) : null}
        <Button variant="primary" onClick={() => save(path)} disabled={busy || !path.trim()}>
          Utiliser ce dossier
        </Button>
      </div>
      <p className="muted small">
        Il contiendra vos vidéos (<code>output/</code>), les journaux et la musique importée. Si vous choisissez le dossier
        actuel du dépôt, vos runs existants sont repris tels quels. Un <code>.env</code> ou un <code>settings.yaml</code>{" "}
        présent dans ce dossier est ignoré par l'application.
      </p>
      {error ? <p className="error">{error}</p> : null}
    </div>
  );
}
