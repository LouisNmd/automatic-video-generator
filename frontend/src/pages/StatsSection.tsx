import { useEffect, useState } from "react";
import { api, json, type StatsConnections } from "../api/client";
import { TextArea } from "../ui/TextArea";
import { Button } from "../ui/Button";
import { TextInput } from "../ui/inputs";
import { Panel } from "../ui/Panel";

/** Réglages › Statistiques: read-only access to YouTube and Instagram. Credentials go to the keychain, never back. */
export function StatsSection() {
  const [connections, setConnections] = useState<StatsConnections | null>(null);
  const [client, setClient] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<StatsConnections>("/api/stats/connections").then(setConnections, (e: Error) => setError(e.message));
  }, []);

  const call = (path: string, init?: RequestInit, after?: () => void) =>
    api<StatsConnections>(path, init).then(
      (next) => {
        setConnections(next);
        setError(null);
        after?.();
      },
      (e: Error) => setError(e.message),
    );

  // While Google's page is open, ask again until the connection is made.
  useEffect(() => {
    if (connections?.youtube.state !== "connecting") return;
    const timer = window.setInterval(() => void call("/api/stats/connections"), 2000);
    return () => window.clearInterval(timer);
  }, [connections?.youtube.state]);

  if (!connections) return error ? <p className="error">{error}</p> : null;
  const youtube = connections.youtube;
  const instagram = connections.instagram;

  return (
    <Panel title="Statistiques" level={3} aria-label="Statistiques">
      <p className="muted small">
        Lecture seule, par les API des plateformes : aucun chiffre n'est saisi à la main. Rien n'est lu en arrière-plan :
        seulement quand vous cliquez sur « Actualiser » ou ouvrez une vidéo publiée. TikTok n'est pas mesuré.
      </p>
      {error ? <p className="error">{error}</p> : null}

      <h4>YouTube</h4>
      {youtube.state === "unset" ? (
        <>
          <p className="small">
            Collez le contenu du fichier client Google (type « Application de bureau », projet en mode test, vous comme
            seul testeur ; pas à pas dans le README).
          </p>
          <TextArea
            aria-label="Fichier client Google"
            value={client}
            onChange={(e) => setClient(e.target.value)}
          />
          <Button
            disabled={!client.trim()}
            onClick={() => void call("/api/stats/youtube/client", json("PUT", { content: client }), () => setClient(""))}
          >
            Enregistrer le fichier client
          </Button>
        </>
      ) : null}
      {youtube.state === "ready" ? (
        <Button onClick={() => void call("/api/stats/youtube/connect", { method: "POST" })}>
          Connecter YouTube (lecture seule)
        </Button>
      ) : null}
      {youtube.state === "connecting" ? <p className="small">{youtube.note}</p> : null}
      {youtube.state === "connected" ? (
        <p className="small">
          YouTube est connecté. En mode test, l'autorisation expire au bout de 7 jours : un badge « Reconnecter YouTube »
          s'affiche alors.{" "}
          <Button onClick={() => void call("/api/stats/youtube/connect", { method: "POST" })}>Reconnecter YouTube</Button>{" "}
          <Button onClick={() => void call("/api/stats/youtube", { method: "DELETE" })}>Déconnecter</Button>
        </p>
      ) : null}

      <h4>Instagram</h4>
      <p className="muted small">Nécessite un compte professionnel (créateur ou entreprise) ; sinon l'app l'indique sans erreur.</p>
      {instagram.state === "connected" ? (
        <Button onClick={() => void call("/api/stats/instagram", { method: "DELETE" })}>Déconnecter Instagram</Button>
      ) : (
        <>
          <TextInput
            type="password"
            aria-label="Jeton d'accès Instagram"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="off"
          />
          <Button
            disabled={!token.trim()}
            onClick={() => void call("/api/stats/instagram/token", json("PUT", { value: token }), () => setToken(""))}
          >
            Connecter Instagram
          </Button>
        </>
      )}
    </Panel>
  );
}
