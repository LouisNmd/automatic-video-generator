import { useState } from "react";
import { api, json, type AppInfo } from "../api/client";
import { BugReportButton } from "../components/BugReportButton";
import { InstallSection } from "./InstallSection";
import { KeysSection } from "./KeysSection";
import { SettingsFormSection } from "./SettingsFormSection";
import { StatsSection } from "./StatsSection";
import { UpdateSection } from "./UpdateSection";
import { WorkdirPicker } from "./WorkdirPicker";

export function SettingsPage({ info, onInfo }: { info: AppInfo; onInfo: (info: AppInfo) => void }) {
  const [refresh, setRefresh] = useState(0);
  const bump = () => setRefresh((n) => n + 1);
  return (
    <section>
      <header className="page-header">
        <h2>Réglages</h2>
      </header>
      <section className="card">
        <h3>Dossier de travail</h3>
        <WorkdirPicker
          info={info}
          onChange={(next) => {
            onInfo(next);
            bump();
          }}
        />
        <button onClick={() => api("/api/app/open", json("POST", {}))}>Ouvrir dans le Finder</button>
      </section>
      <KeysSection onChange={bump} />
      <StatsSection />
      <InstallSection refresh={refresh} />
      <SettingsFormSection />
      <UpdateSection />
      <section className="card">
        <h3>Un problème ?</h3>
        <BugReportButton />
      </section>
      <p className="muted small">
        Réglages enregistrés dans <code>{info.settings_file}</code> · version {info.version}
      </p>
    </section>
  );
}
