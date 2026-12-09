import { useEffect, useMemo, useState } from "react";
import { ApiError, api, json, type SettingsForm } from "../api/client";
import { fieldsOf, getPath, parseInput, setPath, type Field, type JsonSchema } from "../settingsSchema";

type Values = Record<string, unknown>;
type Form = SettingsForm;

/** False when a block is hidden by its rule (see SHOW_WHEN in settings_form.py). Hidden values are kept. */
export function isShown(path: string, values: Values, form: Form): boolean {
  const alternatives = form.show_when[path];
  if (!alternatives) return true;
  return alternatives.some((all) =>
    all.every((c) => {
      const current = String(getPath(values, c.field) ?? "");
      return c.equals !== null && c.equals !== undefined ? current === c.equals : current !== c.differs;
    }),
  );
}

/** The value a field shows instead of its own, when another field imposes it (PINNED); null when it is free. */
export function pinnedOf(path: string, values: Values, form: Form): { value: string; note: string } | null {
  const rule = form.pinned[path];
  if (!rule) return null;
  return rule.allowed.includes(String(getPath(values, rule.field) ?? "")) ? null : { value: rule.value, note: rule.note };
}

function FieldInput({ field, values, onChange, form }: { field: Field; values: Values; onChange: (v: Values) => void; form: Form }) {
  const [label, help] = form.labels[field.path] ?? [field.name, ""];
  const value = getPath(values, field.path);
  const set = (next: unknown) => onChange(setPath(values, field.path, next));
  if (field.kind === "group") {
    return (
      <fieldset className="subgroup">
        <legend>{label}</legend>
        {shownFields(field.children ?? [], values, form).map((child) => (
          <FieldInput key={child.path} field={child} values={values} onChange={onChange} form={form} />
        ))}
      </fieldset>
    );
  }
  const id = `setting-${field.path}`;
  const choices = form.choices[field.path];
  let input: React.ReactNode;
  if (field.kind === "boolean") {
    input = <input id={id} type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} />;
  } else if (field.kind === "select" || choices) {
    const pin = pinnedOf(field.path, values, form);
    const options = field.options ?? Object.keys(choices ?? {});
    input = (
      <select
        id={id}
        disabled={!!pin}
        value={pin ? pin.value : String(value ?? "")}
        onChange={(e) => set(e.target.value)}
      >
        {options.map((o) => (
          <option key={o} value={o}>
            {pin && o === pin.value ? pin.note : (choices?.[o] ?? o)}
          </option>
        ))}
      </select>
    );
  } else if (field.kind === "json") {
    input = <JsonInput id={id} value={value} onChange={set} />;
  } else {
    input = <TextInput id={id} field={field} value={value} onChange={set} />;
  }
  return (
    <div className={`setting setting-${field.kind}`}>
      <label htmlFor={id}>{label}</label>
      {input}
      {help ? <span className="muted small">{help}</span> : null}
    </div>
  );
}

/** The fields of a block that its rules show. */
function shownFields(fields: Field[], values: Values, form: Form): Field[] {
  return fields.filter((f) => isShown(f.path, values, form));
}

const show = (value: unknown) =>
  Array.isArray(value) ? value.join(", ") : value === null || value === undefined ? "" : String(value);

/** Text, numbers and lists: what is typed stays on screen ("1," while typing 1,5), the parsed value is stored. */
function TextInput({ id, field, value, onChange }: { id: string; field: Field; value: unknown; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(() => show(value));
  const [seen, setSeen] = useState(value);
  // A value changed elsewhere (reset to defaults, reload) replaces what was typed.
  if (seen !== value) {
    setSeen(value);
    if (JSON.stringify(parseInput(field, text)) !== JSON.stringify(value)) setText(show(value));
  }
  const change = (next: string) => {
    setText(next);
    onChange(parseInput(field, next));
  };
  if (typeof value === "string" && value.length > 60) {
    return <textarea id={id} rows={3} value={text} onChange={(e) => change(e.target.value)} />;
  }
  const numeric = field.kind === "number" || field.kind === "integer";
  return <input id={id} value={text} inputMode={numeric ? "decimal" : undefined} onChange={(e) => change(e.target.value)} />;
}

/** Dictionaries (price lists…) are edited as JSON; kept as typed until it parses. */
function JsonInput({ id, value, onChange }: { id: string; value: unknown; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(() => JSON.stringify(value, null, 2));
  const [bad, setBad] = useState(false);
  return (
    <>
      <textarea
        id={id}
        rows={Math.min(12, text.split("\n").length + 1)}
        className={bad ? "invalid" : ""}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          try {
            onChange(JSON.parse(e.target.value));
            setBad(false);
          } catch {
            setBad(true);
          }
        }}
      />
      {bad ? <span className="error small">JSON invalide</span> : null}
    </>
  );
}

/** The whole settings page of the engine, generated from the `Settings` model. */
export function SettingsFormSection() {
  const [form, setForm] = useState<SettingsForm | null>(null);
  const [values, setValues] = useState<Values>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);

  const load = () =>
    api<SettingsForm>("/api/settings/form").then((f) => {
      setForm(f);
      setValues(f.values as Values);
    });
  useEffect(() => {
    void load();
  }, []);

  const schema = form?.json_schema as JsonSchema | undefined;
  const fields = useMemo(() => (schema ? fieldsOf(schema, schema, "", form?.hidden ?? []) : []), [schema, form?.hidden]);
  if (!form) return <p className="muted">Chargement des réglages…</p>;
  const general = fields.filter((f) => f.kind !== "group");
  const groups = fields.filter((f) => f.kind === "group");

  const save = async (next: Values) => {
    setErrors([]);
    setSaved(false);
    try {
      await api("/api/settings", json("PUT", { values: next }));
      setSaved(true);
      await load();
    } catch (e) {
      setErrors(e instanceof ApiError && e.details.length ? e.details : [(e as Error).message]);
    }
  };

  const reset = (section: string) => {
    const defaults = form.defaults as Values;
    if (section === "general") {
      let next = values;
      for (const f of general) next = setPath(next, f.path, defaults[f.path]);
      setValues(next);
    } else {
      setValues({ ...values, [section]: defaults[section] });
    }
  };

  const importMusic = async (file: File | undefined) => {
    if (!file) return;
    try {
      await api("/api/settings/music", { method: "PUT", body: file, headers: { "Content-Type": file.type || "audio/mpeg" } });
      await load();
    } catch (e) {
      setErrors([(e as Error).message]);
    }
  };

  const section = (key: string, children: React.ReactNode) => {
    const [title, help] = form.sections[key] ?? [key, ""];
    return (
      <details key={key} className="card settings-section" open={key === "general"}>
        <summary>
          <strong>{title}</strong> <span className="muted small">{help}</span>
        </summary>
        {children}
        {key === "assembler" ? (
          <div className="setting">
            <label>Importer une musique de fond (MP3, M4A ou WAV)</label>
            <input type="file" accept="audio/mpeg,audio/mp4,audio/wav,.mp3,.m4a,.wav" onChange={(e) => void importMusic(e.target.files?.[0])} />
          </div>
        ) : null}
        <button className="link small" onClick={() => reset(key)}>
          Revenir aux valeurs par défaut
        </button>
      </details>
    );
  };

  return (
    <section>
      <h3>Réglages du pipeline</h3>
      <p className="small muted">
        Changer un réglage de voix ou d'image refait les éléments concernés au prochain « Reprendre » (la voix entière, ou
        les images). Les clés API se règlent plus haut, jamais ici.
      </p>
      {section(
        "general",
        general.map((f) => <FieldInput key={f.path} field={f} values={values} onChange={setValues} form={form} />),
      )}
      {groups.map((g) =>
        section(
          g.name,
          shownFields(g.children ?? [], values, form).map((f) => (
            <FieldInput key={f.path} field={f} values={values} onChange={setValues} form={form} />
          )),
        ),
      )}
      {errors.length ? (
        <ul className="error">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      ) : null}
      {saved ? <p className="ok small">Réglages enregistrés.</p> : null}
      <div className="actions sticky-save">
        <button className="primary" onClick={() => save(values)}>
          Enregistrer les réglages
        </button>
        <button onClick={() => setValues(form.values as Values)}>Annuler les modifications</button>
      </div>
    </section>
  );
}
