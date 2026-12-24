import { Spinner } from "../../ui/Spinner";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { ApiError, api, json, type AppInfo, type FoldersState, type SettingsForm } from "../../api/client";
import { fieldsOf, getPath, parseInput, setPath, type Field, type JsonSchema } from "../../settingsSchema";
import { TextArea } from "../../ui/TextArea";
import { useAskUnsaved } from "../../shared/Confirm";
import { useLeaveGuard } from "../../shared/drafts";
import { Button, LinkButton } from "../../ui/Button";
import { Checkbox, FileInput, Select, TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";

type Values = Record<string, unknown>;

/** The two settings that hold a folder of the user: a picker, and the state of the folder under the field. */
const FOLDER_FIELDS: Record<string, "music"> = { "assembler.music_folder": "music" };
const FoldersContext = createContext<{ state: FoldersState | null; canPick: boolean }>({ state: null, canPick: false });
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
    input = <Checkbox id={id} checked={!!value} onChange={(e) => set(e.target.checked)} />;
  } else if (field.kind === "select" || choices) {
    const pin = pinnedOf(field.path, values, form);
    const options = field.options ?? Object.keys(choices ?? {});
    input = (
      <Select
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
      </Select>
    );
  } else if (field.path in FOLDER_FIELDS) {
    input = <FolderInput id={id} kind={FOLDER_FIELDS[field.path]} value={String(value ?? "")} onChange={set} />;
  } else if (field.kind === "multiline") {
    input = <TextArea id={id} value={String(value ?? "")} maxLength={1000} onChange={(e) => set(e.target.value)} />;
  } else if (field.kind === "json") {
    input = <JsonInput id={id} value={value} onChange={set} />;
  } else {
    input = <TextSetting id={id} field={field} value={value} onChange={set} />;
  }
  return (
    <div className={`setting setting-${field.kind}`}>
      <label htmlFor={id}>{label}</label>
      {input}
      {help ? <span className="muted small">{help}</span> : null}
    </div>
  );
}

/** A folder of the user: typed by hand or chosen with the system picker (when the window has one), and removable. */
function FolderInput({ id, kind, value, onChange }: { id: string; kind: "music"; value: string; onChange: (v: string) => void }) {
  const { state, canPick } = useContext(FoldersContext);
  const [error, setError] = useState<string | null>(null);
  const status = state?.[kind];
  const pick = () =>
    api<{ path: string | null }>("/api/app/pick-folder", json("POST", { start: value || null })).then(
      (picked) => {
        setError(null);
        if (picked.path) onChange(picked.path);
      },
      (e: Error) => setError(e.message),
    );
  return (
    <>
      <span className="row">
        <TextInput id={id} value={value} spellCheck={false} placeholder="/Users/vous/Musique/…" onChange={(e) => onChange(e.target.value)} />
        {canPick ? (
          <Button onClick={() => pick()}>
            Choisir…
          </Button>
        ) : null}
        {value ? (
          <Button onClick={() => onChange("")}>
            Retirer
          </Button>
        ) : null}
      </span>
      {error ? <span className="error small">{error}</span> : null}
      {status?.defined && value ? (
        <span className={status.count > 0 ? "muted small" : "warning small"} role="status">
          {status.message}
        </span>
      ) : null}
    </>
  );
}

/** The fields of a block that its rules show. */
function shownFields(fields: Field[], values: Values, form: Form): Field[] {
  return fields.filter((f) => isShown(f.path, values, form));
}

const show = (value: unknown) =>
  Array.isArray(value) ? value.join(", ") : value === null || value === undefined ? "" : String(value);

/** Text, numbers and lists: what is typed stays on screen ("1," while typing 1,5), the parsed value is stored. */
function TextSetting({ id, field, value, onChange }: { id: string; field: Field; value: unknown; onChange: (v: unknown) => void }) {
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
    return <TextArea id={id} value={text} onChange={(e) => change(e.target.value)} />;
  }
  const numeric = field.kind === "number" || field.kind === "integer";
  return <TextInput id={id} value={text} inputMode={numeric ? "decimal" : undefined} onChange={(e) => change(e.target.value)} />;
}

/** Dictionaries (price lists…) are edited as JSON; kept as typed until it parses. */
function JsonInput({ id, value, onChange }: { id: string; value: unknown; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(() => JSON.stringify(value, null, 2));
  const [bad, setBad] = useState(false);
  return (
    <>
      <TextArea
        id={id}
        className={bad ? "code invalid" : "code"}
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
  const [folders, setFolders] = useState<FoldersState | null>(null);
  const [canPick, setCanPick] = useState(false);
  const askUnsaved = useAskUnsaved();
  // The update closes the app (#366): a changed form is asked about first.
  useLeaveGuard(async () => {
    if (!form || JSON.stringify(values) === JSON.stringify(form.values)) return true;
    const answer = await askUnsaved();
    if (answer === "cancel") return false;
    if (answer === "discard") {
      setValues(form.values as Values);
      return true;
    }
    try {
      await api("/api/settings", json("PUT", { values }));
      return true;
    } catch (e) {
      setErrors(e instanceof ApiError && e.details.length ? e.details : [(e as Error).message]);
      return false;
    }
  });

  const load = () =>
    Promise.all([
      api<SettingsForm>("/api/settings/form"),
      api<FoldersState>("/api/settings/folders").catch(() => null),
    ]).then(([f, state]) => {
      setForm(f);
      setValues(f.values as Values);
      setFolders(state);
    });
  useEffect(() => {
    api<AppInfo>("/api/app").then(
      (info) => setCanPick(!!info.can_pick_folder),
      () => setCanPick(false),
    );
  }, []);
  useEffect(() => {
    void load();
  }, []);

  const schema = form?.json_schema as JsonSchema | undefined;
  const fields = useMemo(() => (schema ? fieldsOf(schema, schema, "", form?.hidden ?? []) : []), [schema, form?.hidden]);
  if (!form) return <p className="muted"><Spinner>Chargement des réglages…</Spinner></p>;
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
      <Disclosure key={key} className="card settings-section" open={key === "general"} title={<>
          <strong>{title}</strong> <span className="muted small">{help}</span>
        </>}>
        {children}
        {key === "assembler" ? (
          <div className="setting">
            <label>Importer une musique de fond (MP3, M4A ou WAV)</label>
            <FileInput accept="audio/mpeg,audio/mp4,audio/wav,.mp3,.m4a,.wav" onChange={(e) => importMusic(e.target.files?.[0])} />
          </div>
        ) : null}
        <LinkButton className="small" onClick={() => reset(key)}>
          Revenir aux valeurs par défaut
        </LinkButton>
      </Disclosure>
    );
  };

  return (
    <FoldersContext.Provider value={{ state: folders, canPick }}>
      <section>
        <h3>Réglages du pipeline</h3>
        <p className="small muted">
          Changer un réglage de voix ou d'image refait les éléments concernés à la prochaine relance de l'étape (la voix entière, ou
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
          <Button variant="primary" onClick={() => save(values)}>
            Enregistrer les réglages
          </Button>
          <Button onClick={() => setValues(form.values as Values)}>Annuler les modifications</Button>
        </div>
      </section>
    </FoldersContext.Provider>
  );
}
