import { sceneNumber } from "../format";
import type { RunDetail } from "../api/client";

type Warning = NonNullable<RunDetail["quality"]>[number];

/**
 * « Qualité » (#120): what the existing checks say about the stage being looked at. It signals, the person decides:
 * nothing here disables « Valider et continuer ». Each warning points to its row of the registry of sources.
 */
export function QualityPanel({ warnings, stage }: { warnings: Warning[]; stage: string | null }) {
  const here = warnings.filter((warning) => warning.stage === stage);
  return (
    <section className="quality-panel small" aria-label="Qualité">
      <h4>Qualité</h4>
      {here.length === 0 ? (
        <p className="muted">Aucun avertissement à cette étape.</p>
      ) : (
        <ul>
          {here.map((warning, index) => (
            <li key={`${warning.rule}-${index}-${warning.message}`}>
              {warning.scene != null ? <strong>Scène {sceneNumber(warning.scene)} · </strong> : null}
              {warning.message}{" "}
              <a href={warning.url} target="_blank" rel="noreferrer" aria-label={`Source de la règle ${warning.rule}`}>
                {warning.rule}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
