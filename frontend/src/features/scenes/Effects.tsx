import type { components } from "../../api/schema";
import { Slider } from "../../ui/Slider";
import { Button, LinkButton } from "../../ui/Button";
import { Checkbox } from "../../ui/inputs";

export type Effect = components["schemas"]["EffectView"];

const word = (v: number) => (v < 100 ? "discret" : v > 100 ? "marqué" : "normal");

interface Props {
  number: number;
  effects: Effect[];
  manual: boolean;
  known: boolean;
  intensity: number;
  warning: string | null;
  disabled: boolean;
  onChange: (body: { effects?: string[] | null; intensity?: number | null }) => void;
  /** The free preview of the scene; absent while drawings are still to be made (and paid). */
  onPreview?: () => void;
}

/** « Effets » (#381): what moves in the scene, as boxes, with one strength for all. The server decides everything. */
export function Effects({ number, effects, manual, known, intensity, warning, disabled, onChange, onPreview }: Props) {
  const groups = [...new Set(effects.map((e) => e.group))];
  const toggle = (id: string, on: boolean) => {
    // Snow and rain exclude each other: ticking one unticks the other.
    const other = id === "snow" ? "rain" : id === "rain" ? "snow" : null;
    const ids = effects.filter((e) => (e.id === id ? on : e.checked && !(on && e.id === other))).map((e) => e.id);
    onChange({ effects: ids });
  };
  return (
    <fieldset className="fx">
      <legend className="visually-hidden">Effets de la scène {number}</legend>
      <div className="fx-head">
        <h5>Effets</h5>
        <span className="fx-state">{manual ? "modifiés par vous" : "choix automatique"}</span>
      </div>
      {known ? null : <p className="small muted">Ce que ce dessin permet sera vérifié au prochain aperçu.</p>}
      {groups.map((group) => (
        <div className="fx-group" role="group" aria-label={group} key={group}>
          <span>{group}</span>
          <div className="fx-grid">
            {effects
              .filter((e) => e.group === group)
              .map((e) => {
                const off = e.available === false;
                const why = `fx-${number}-${e.id}`;
                return (
                  <label key={e.id} className={`fx-item${off ? " off" : e.checked ? " on" : ""}`}>
                    <Checkbox
                      checked={!off && (e.checked ?? false)}
                      disabled={disabled || off}
                      aria-label={e.label}
                      aria-describedby={off ? why : undefined}
                      onChange={(event) => toggle(e.id, event.target.checked)}
                    />
                    <span>
                      {e.label}
                      {off ? <small id={why}>{e.reason}</small> : null}
                    </span>
                  </label>
                );
              })}
          </div>
        </div>
      ))}
      {warning ? (
        <p className="small" role="status">
          {warning}
        </p>
      ) : null}
      <Slider
        label="Intensité"
        value={intensity}
        min={25}
        max={175}
        step={25}
        ticks={["Discret", "Normal", "Marqué"]}
        format={(v) => `${v} %`}
        describe={(v) => `${v} %, ${word(v)}`}
        disabled={disabled || (known && !effects.some((e) => e.checked && e.available))}
        onCommit={(v) => onChange({ intensity: v })}
      />
      <div className="fx-foot">
        {manual ? (
          <LinkButton disabled={disabled} onClick={() => onChange({ effects: null, intensity: null })}>
            Revenir au choix automatique
          </LinkButton>
        ) : (
          <span />
        )}
        {onPreview ? (
          <Button size="small" disabled={disabled} onClick={onPreview}>
            Aperçu de la scène {number} · gratuit
          </Button>
        ) : null}
      </div>
    </fieldset>
  );
}
