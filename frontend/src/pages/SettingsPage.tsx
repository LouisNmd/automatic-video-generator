import { useState } from "react";
import { type AppInfo } from "../api/client";
import { BugReportButton } from "../shared/BugReportButton";
import { InstallSection } from "../features/settings/InstallSection";
import { KeysSection } from "../features/settings/KeysSection";
import { ModelsSection } from "../shared/ParallaxModels";
import { SettingsFormSection } from "../features/settings/SettingsFormSection";
import { UpdateSection } from "../features/update/UpdateSection";
import { WorkdirPicker } from "../features/settings/WorkdirPicker";
import { Button } from "../ui/Button";
import { Panel } from "../ui/Panel";
import { openFolder } from "../api/runs";

export function SettingsPage({ info, onInfo }: { info: AppInfo; onInfo: (info: AppInfo) => void }) {
  const [openError, setOpenError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const bump = () => setRefresh((n) => n + 1);
  return (
    <section>
      <header className="page-header">
        <h2>Réglages</h2>
      </header>
      <Panel title="Dossier de travail" level={3}>
        <WorkdirPicker
          info={info}
          onChange={(next) => {
            onInfo(next);
            bump();
          }}
        />
        <Button onClick={() => openFolder().catch((e: Error) => setOpenError(e.message))}>Ouvrir dans le Finder</Button>
        {openError ? <p className="error small" role="alert">{openError}</p> : null}
      </Panel>
      <KeysSection onChange={bump} />
      <InstallSection refresh={refresh} />
      <SettingsFormSection />
      <ModelsSection />
      <UpdateSection />
      <Panel title="Un problème ?" level={3}>
        <BugReportButton />
      </Panel>
      <p className="muted small">
        Réglages enregistrés dans <code>{info.settings_file}</code> · version {info.version}
      </p>
    </section>
  );
}
