import { formatUsd } from "../../format";
import { Select } from "../../ui/inputs";
import type { View } from "./engine2dModel";

const cost = (n: number, usd: number) => (n ? ` · ${n} dessin${n > 1 ? "s" : ""} à faire (≈ ${formatUsd(usd)})` : "");

/** The plan type of the scene: each choice says what it would draw, or why it cannot be played. */
export function PlanSelect({
  number,
  recipe,
  options,
  disabled,
  onChange,
}: {
  number: number;
  recipe: View["recipe"];
  options: View["options"];
  disabled: boolean;
  onChange: (recipe: string) => void;
}) {
  return (
    <label>
      Plan type{" "}
      <Select
        aria-label={`Plan type de la scène ${number}`}
        value={recipe ?? ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        {recipe ? null : (
          <option value="" disabled>
            Choisir un plan…
          </option>
        )}
        {options.map((o) => (
          <option key={o.recipe} value={o.recipe} disabled={!o.playable}>
            {o.label}
            {o.automatic ? " · choix automatique" : ""}
            {o.playable
              ? `${cost(o.new_drawings, o.usd_high)}${o.why_not ? ` · ${o.why_not}` : ""}`
              : ` · impossible : ${o.why_not ?? ""}`}
          </option>
        ))}
      </Select>
    </label>
  );
}
