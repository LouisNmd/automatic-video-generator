import { useEffect, useState } from "react";
import { api, json, type KeyState } from "../api/client";

/** API keys stored in the macOS keychain. The server only says whether each key is set, never its value. */
export function KeysSection({ onChange }: { onChange?: () => void }) {
  const [keys, setKeys] = useState<KeyState[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<KeyState[]>("/api/keys").then(setKeys, (e: Error) => setError(e.message));
  }, []);

  const done = (list: KeyState[], name: string) => {
    setKeys(list);
    setDrafts((d) => ({ ...d, [name]: "" }));
    setEditing((e) => ({ ...e, [name]: false }));
    setError(null);
    onChange?.();
  };

  const save = (name: string) =>
    api<KeyState[]>(`/api/keys/${name}`, json("PUT", { value: drafts[name] ?? "" })).then(
      (list) => done(list, name),
      (e: Error) => setError(e.message),
    );

  const remove = (key: KeyState) => {
    if (!window.confirm(`Supprimer la clé ${key.label} du trousseau ?`)) return;
    api<KeyState[]>(`/api/keys/${key.name}`, { method: "DELETE" }).then(
      (list) => done(list, key.name),
      (e: Error) => setError(e.message),
    );
  };

  return (
    <section className="card">
      <h3>Clés API</h3>
      <p className="muted small">
        Rangées dans le trousseau macOS. Elles ne sont jamais réaffichées ni écrites dans un fichier ; seules les tâches
        lancées par l'application les reçoivent.
      </p>
      {error ? <p className="error">{error}</p> : null}
      <table className="keys">
        <tbody>
          {keys.map((key) => (
            <tr key={key.name}>
              <th scope="row">
                {key.label}
                <div className="muted small">{key.purpose}</div>
              </th>
              <td>
                <span className={key.set ? "pill pill-ok" : "pill"}>{key.set ? "définie" : "absente"}</span>
              </td>
              <td className="key-actions">
                {editing[key.name] || !key.set ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      save(key.name);
                    }}
                  >
                    <input
                      type="password"
                      autoComplete="off"
                      aria-label={`Nouvelle valeur pour ${key.label}`}
                      placeholder={key.set ? "Nouvelle valeur" : "Coller la clé"}
                      value={drafts[key.name] ?? ""}
                      onChange={(e) => setDrafts((d) => ({ ...d, [key.name]: e.target.value }))}
                    />
                    <button type="submit" disabled={!(drafts[key.name] ?? "").trim()}>
                      Enregistrer
                    </button>
                    {key.url ? (
                      <a href={key.url} target="_blank" rel="noreferrer" className="small">
                        obtenir
                      </a>
                    ) : null}
                  </form>
                ) : (
                  <>
                    <button onClick={() => setEditing((e) => ({ ...e, [key.name]: true }))}>Remplacer</button>
                    <button className="danger" onClick={() => remove(key)}>
                      Supprimer
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
