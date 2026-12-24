import { useCallback, useEffect, useState } from "react";
import { type Check } from "../../api/client";
import { Button } from "../../ui/Button";
import { installChecks } from "../../api/settings";

const ICONS: Record<string, string> = { ok: "✓", warning: "!", error: "✗" };

/** Installation status: keys, ffmpeg/ffprobe, libass, working folder. */
export function InstallSection({ refresh = 0 }: { refresh?: number }) {
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => installChecks().then(setChecks, (e: Error) => setError(e.message)), []);
  useEffect(() => {
    load();
  }, [load, refresh]);

  const allGood = checks?.every((c) => c.level !== "error");
  return (
    <section className="card">
      <h3>
        État de l'installation{" "}
        {checks ? <span className={allGood ? "pill pill-ok" : "pill pill-error"}>{allGood ? "prête" : "à compléter"}</span> : null}
      </h3>
      {error ? <p className="error">{error}</p> : null}
      <ul className="checks">
        {checks?.map((c) => (
          <li key={c.id} className={`check check-${c.level}`}>
            <span aria-hidden="true">{ICONS[c.level]}</span> <strong>{c.label}</strong> <span className="muted">{c.detail}</span>
          </li>
        ))}
      </ul>
      <Button onClick={load}>Vérifier à nouveau</Button>
    </section>
  );
}
