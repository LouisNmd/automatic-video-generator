import { useEffect, useRef, useState } from "react";
import { api, type Account, type JobView } from "../api/client";
import { JobPanel } from "../components/JobPanel";

/** Publishing accounts: YouTube client file and OAuth, TikTok OAuth, Instagram token validity. */
export function AccountsSection() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const load = () => api<Account[]>("/api/accounts").then(setAccounts, (e: Error) => setError(e.message));
  useEffect(() => {
    void load();
  }, []);

  const importClient = async (picked: File | undefined) => {
    if (!picked) return;
    setError(null);
    try {
      setAccounts(await api<Account[]>("/api/accounts/youtube/client", { method: "PUT", body: picked }));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const connect = async (platform: string) => {
    setError(null);
    try {
      setJob((await api<JobView>(`/api/accounts/${platform}/connect`, { method: "POST" })).id);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const disconnect = async (platform: string) => {
    if (!window.confirm("Déconnecter ce compte ? Il faudra le reconnecter pour publier.")) return;
    setAccounts(await api<Account[]>(`/api/accounts/${platform}`, { method: "DELETE" }));
  };

  return (
    <section className="card">
      <h3>Comptes de publication</h3>
      {error ? <p className="error small">{error}</p> : null}
      <table className="keys">
        <tbody>
          {accounts.map((a) => (
            <tr key={a.platform}>
              <th scope="row">{a.label}</th>
              <td>
                <span className={a.connected ? "pill pill-ok" : "pill"}>{a.connected ? "connecté" : "non connecté"}</span>
                <div className="muted small">{a.detail}</div>
                {a.warning ? <div className="warn small">{a.warning}</div> : null}
              </td>
              <td className="key-actions">
                {a.platform === "youtube" ? (
                  <>
                    <input ref={file} type="file" accept="application/json,.json" hidden onChange={(e) => void importClient(e.target.files?.[0])} />
                    <button onClick={() => file.current?.click()}>Importer le fichier client…</button>
                  </>
                ) : null}
                {a.platform !== "instagram" ? (
                  <>
                    <button className="primary" disabled={!a.can_connect} onClick={() => connect(a.platform)}>
                      {a.connected ? "Reconnecter" : "Connecter"}
                    </button>
                    {a.connected ? <button onClick={() => disconnect(a.platform)}>Déconnecter</button> : null}
                  </>
                ) : (
                  <span className="small muted">Identifiant et jeton dans Clés API</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small muted">
        « Connecter » ouvre votre navigateur sur la page d'autorisation de la plateforme ; revenez ensuite à l'app. Les jetons
        sont rangés dans ~/Library/Application Support/Video Generator/secrets/, jamais dans le dossier de travail.
      </p>
      {job ? <JobPanel key={job} jobId={job} onEnd={() => void load()} /> : null}
    </section>
  );
}
