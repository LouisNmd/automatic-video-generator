import { useEffect, useState } from "react";
import { api, type AppInfo } from "./api/client";
import { UpdateBanner } from "./components/UpdateBanner";
import { CostsPage } from "./pages/CostsPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WorkdirPicker } from "./pages/WorkdirPicker";

type Page = "runs" | "costs" | "settings";

const HASHES: Record<string, Page> = { "#/reglages": "settings", "#/couts": "costs" };
const pageFromHash = (): Page => HASHES[window.location.hash] ?? "runs";

export function App() {
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState<Page>(pageFromHash);

  useEffect(() => {
    api<AppInfo>("/api/app").then(setInfo, (e: Error) => setError(e.message));
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (error) return <main className="center error">Impossible de joindre le moteur : {error}</main>;
  if (!info) return <main className="center muted">Chargement…</main>;

  if (!info.workdir) {
    return (
      <main className="center onboarding">
        <h1>Bienvenue dans Video Generator</h1>
        <p>Choisissez d'abord le dossier où seront rangées vos vidéos.</p>
        <WorkdirPicker info={info} onChange={setInfo} />
      </main>
    );
  }

  return (
    <div className="layout">
      <nav className="sidebar" aria-label="Navigation">
        <h1>Video Generator</h1>
        <a href="#/" aria-current={page === "runs" ? "page" : undefined}>
          Vidéos
        </a>
        <a href="#/couts" aria-current={page === "costs" ? "page" : undefined}>
          Coûts
        </a>
        <a href="#/reglages" aria-current={page === "settings" ? "page" : undefined}>
          Réglages
        </a>
      </nav>
      <main className="content">
        <UpdateBanner />
        {page === "runs" ? <RunsPage workdir={info.workdir} /> : null}
        {page === "costs" ? <CostsPage /> : null}
        {page === "settings" ? <SettingsPage info={info} onInfo={setInfo} /> : null}
      </main>
    </div>
  );
}
