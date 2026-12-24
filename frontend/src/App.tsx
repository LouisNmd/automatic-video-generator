import { Spinner } from "./ui/Spinner";
import { useEffect, useState } from "react";
import icon from "../../assets/icon/icon.svg";
import { type AppInfo, type KeychainState } from "./api/client";
import { ConfirmProvider } from "./shared/Confirm";
import { KeychainNotice } from "./features/settings/KeychainNotice";
import { UpdateBanner } from "./features/update/UpdateBanner";
import { NewVideoPage } from "./features/new-video/NewVideoPage";
import { VoicesPage } from "./features/voices/VoicesPage";
import { CostsPage } from "./features/costs/CostsPage";
import { RunPage } from "./pages/RunPage";
import { ComponentsPage } from "./pages/ComponentsPage";
import { RunsPage } from "./features/runs/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WorkdirPicker } from "./features/settings/WorkdirPicker";
import { updateStarted } from "./api/update";
import { appInfo, keychainState } from "./api/settings";

type Page = "runs" | "costs" | "settings" | "new" | "voices" | "components" | { run: string; stage?: string; scene?: number };

const HASHES: Record<string, Page> = { "#/reglages": "settings", "#/couts": "costs", "#/nouvelle": "new", "#/voix": "voices", "#/composants": "components" };
export const pageFromHash = (hash = window.location.hash): Page => {
  // #/run/<id> or #/run/<id>/<étape> (the stage the run page shows).
  // #/run/<id>/scenes/<n>: the scene board on scene n (1-based in the address, 0-based inside).
  const match = /^#\/run\/([^/]+)(?:\/([a-z]+)(?:\/(\d+))?)?$/.exec(hash);
  if (match) {
    const scene = match[3] ? Number(match[3]) - 1 : undefined;
    return { run: decodeURIComponent(match[1]), stage: match[2], ...(scene !== undefined && scene >= 0 ? { scene } : {}) };
  }
  return HASHES[hash] ?? "runs";
};

export function App() {
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState<Page>(pageFromHash);
  // undefined: not known yet. Nothing else is asked to the server before, so that macOS asks nothing unannounced.
  const [keychain, setKeychain] = useState<KeychainState | null | undefined>(undefined);

  useEffect(() => {
    // The page is loaded: the proof an update waits for before dropping the previous version (#366).
    updateStarted().catch(() => {});
    appInfo().then(setInfo, (e: Error) => setError(e.message));
    keychainState().then(setKeychain, () => setKeychain(null));
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (error) return <main className="center error">Impossible de joindre le moteur : {error}</main>;
  if (!info || keychain === undefined) return <main className="center muted"><Spinner>Chargement…</Spinner></main>;
  if (keychain?.notice) return <KeychainNotice state={keychain} onDone={() => setKeychain(null)} />;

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
    <ConfirmProvider>
    <div className="layout">
      <nav className="sidebar" aria-label="Navigation">
        <h1 className="brand">
          <img src={icon} alt="" width={28} height={28} />
          Video Generator
        </h1>
        <a href="#/nouvelle" className="new-video" aria-current={page === "new" ? "page" : undefined}>
          + Nouvelle vidéo
        </a>
        <a href="#/" aria-current={page === "runs" || typeof page === "object" ? "page" : undefined}>
          Vidéos
        </a>
        <a href="#/couts" aria-current={page === "costs" ? "page" : undefined}>
          Coûts
        </a>
        <a href="#/voix" aria-current={page === "voices" ? "page" : undefined}>
          Voix et sons
        </a>
        <a href="#/reglages" aria-current={page === "settings" ? "page" : undefined}>
          Réglages
        </a>
      </nav>
      <main className="content">
        <UpdateBanner />
        {page === "runs" ? <RunsPage workdir={info.workdir} /> : null}
        {page === "costs" ? <CostsPage /> : null}
        {page === "new" ? <NewVideoPage /> : null}
        {page === "components" ? <ComponentsPage /> : null}
        {page === "voices" ? <VoicesPage /> : null}
        {typeof page === "object" && "run" in page ? <RunPage key={page.run} id={page.run} stage={page.stage} scene={page.scene} /> : null}
        {page === "settings" ? <SettingsPage info={info} onInfo={setInfo} /> : null}
      </main>
    </div>
    </ConfirmProvider>
  );
}
