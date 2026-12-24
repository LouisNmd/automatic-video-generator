import { useState } from "react";
import { translateFields } from "../api/script";
import { Disclosure } from "../ui/Disclosure";
import { Field } from "../ui/Field";
import { LinkButton } from "../ui/Button";
import { TextArea } from "../ui/TextArea";
import { TextInput } from "../ui/inputs";

/** Written beside every French field: what saving it costs (#466). */
export const TRANSLATION_PRICE = "traduit à l'enregistrement (≈ 0,0001 $)";

/**
 * Under a text written in French: the English really sent, folded and read-only. For a video made before, when the
 * French is not known yet, a link that asks for it (nothing is called before the click).
 */
export function SentText({
  english,
  french,
  run,
  fieldRef,
  onTranslated,
  service = "pour les dessins",
}: {
  english: string;
  french?: string | null;
  run?: string;
  /** ``setting``, ``look:<id>`` or ``motion:<scene>``. */
  fieldRef?: string;
  onTranslated?: () => void;
  service?: string;
}) {
  const [error, setError] = useState<string | null>(null);
  if (french)
    return (
      <Disclosure title={`Texte envoyé ${service}`} summaryProps={{ className: "small" }}>
        <p className="small muted" lang="en">
          {english}
        </p>
      </Disclosure>
    );
  if (!english.trim() || !run || !fieldRef) return null;
  const translate = () =>
    translateFields(run, [fieldRef]).then(
      () => onTranslated?.(),
      (e: Error) => setError(e.message),
    );
  return (
    <p className="small">
      <LinkButton onClick={translate}>Traduire en français</LinkButton>
      {error ? <span className="error"> {error}</span> : null}
    </p>
  );
}

/**
 * A text the person writes in French while a model reads it in English (#466). The caller holds ``value``, started
 * from ``french ?? english``, and sends it as ``<field>_fr`` only when it differs: an unchanged French text never
 * changes the English.
 */
export function FrenchField({
  label,
  value,
  onChange,
  multiline = true,
  disabled,
  ariaLabel,
  english = "",
  french,
  ...sent
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  disabled?: boolean;
  ariaLabel?: string;
  english?: string;
  french?: string | null;
  run?: string;
  fieldRef?: string;
  onTranslated?: () => void;
  service?: string;
}) {
  const props = { value, disabled, "aria-label": ariaLabel };
  return (
    <>
      <Field label={label} hint={`En français, ${TRANSLATION_PRICE}`}>
        {multiline ? (
          <TextArea {...props} onChange={(e) => onChange(e.target.value)} />
        ) : (
          <TextInput {...props} onChange={(e) => onChange(e.target.value)} />
        )}
      </Field>
      {/* The translate link would replace what is being typed: only offered on an untouched field. */}
      <SentText english={english} french={french} {...sent} fieldRef={value === english ? sent.fieldRef : undefined} />
    </>
  );
}
