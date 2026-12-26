import type { DiagramScene, DiagramView, FieldSpec, Sheet } from "../../api/diagram";
import { Button } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { Checkbox, NumberInput, Select, TextInput } from "../../ui/inputs";

type Column = FieldSpec["columns"] extends (infer C)[] | undefined ? C : never;
type Row = Record<string, string | number>;

interface Props {
  spec: FieldSpec;
  sheet: Sheet;
  scene: DiagramScene;
  view: DiagramView;
  change: (patch: Partial<Sheet>) => void;
}

/** One field of a figure, drawn from what the server says of it: the screen knows no rule of its own. */
export function DiagramField({ spec, sheet, scene, view, change }: Props) {
  const value = (sheet as unknown as Record<string, unknown>)[spec.name];
  const set = (next: unknown) => change({ [spec.name]: next } as Partial<Sheet>);
  const label = spec.required ? spec.label : `${spec.label} (facultatif)`;
  const typed = (text: string, upper: boolean) => (upper ? text.toLocaleUpperCase("fr") : text);
  const max = view.max_chars ?? 26;

  if (spec.kind === "check")
    return <Checkbox label={spec.label} checked={!!value} onChange={(e) => set(e.target.checked)} />;
  if (spec.kind === "choice")
    return (
      <Field label={label}>
        <Select value={String(value ?? "")} onChange={(e) => set(e.target.value)}>
          <option value="">à choisir</option>
          {(spec.choices ?? []).map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </Select>
      </Field>
    );
  if (spec.kind === "belief") {
    const ideas = scene.beliefs ?? [];
    return (
      <Field label={label} hint={ideas.length ? undefined : "Aucune idée n'est posée avant cette scène."}>
        <Select value={String(value ?? "")} onChange={(e) => set(e.target.value)}>
          <option value="">à choisir</option>
          {ideas.map((idea) => (
            <option key={idea.id} value={idea.id}>
              « {idea.text} » (scène {idea.scene})
            </option>
          ))}
        </Select>
      </Field>
    );
  }
  if (spec.kind === "number")
    return (
      <Field label={label}>
        <NumberInput value={Number(value) || ""} onChange={(e) => set(Math.trunc(Number(e.target.value)) || 0)} />
      </Field>
    );
  if (spec.kind === "object") {
    const names = (scene.objects ?? []).map((o) => o.name);
    const chosen = String(value ?? "");
    return (
      <Field label={label}>
        <Select value={chosen} onChange={(e) => set(e.target.value)}>
          <option value="">aucun</option>
          {[...new Set([...names, ...(chosen ? [chosen] : [])])].map((name) => (
            <option key={name} value={name}>
              {names.includes(name) ? name : `${name} (introuvable)`}
            </option>
          ))}
        </Select>
      </Field>
    );
  }
  if (spec.kind === "node") {
    const node = (value as { kind: string; name: string } | undefined) ?? { kind: "none", name: "" };
    const names =
      node.kind === "character"
        ? (view.cast ?? []).map((p) => ({ value: p.id, label: p.name }))
        : (scene.objects ?? []).map((o) => ({ value: o.name, label: o.name }));
    return (
      <fieldset className="diagram-node">
        <legend>{spec.label}</legend>
        <Select
          aria-label={`${spec.label} : nature`}
          value={node.kind}
          onChange={(e) => set({ kind: e.target.value, name: "" })}
        >
          {(spec.choices ?? []).map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </Select>
        {node.kind === "text" ? (
          <TextInput
            aria-label={`${spec.label} : mot`}
            value={node.name}
            onChange={(e) => set({ ...node, name: typed(e.target.value, true) })}
          />
        ) : node.kind === "none" ? null : (
          <Select aria-label={`${spec.label} : lequel`} value={node.name} onChange={(e) => set({ ...node, name: e.target.value })}>
            <option value="">à choisir</option>
            {names.map((n) => (
              <option key={n.value} value={n.value}>
                {n.label}
              </option>
            ))}
          </Select>
        )}
      </fieldset>
    );
  }
  if (spec.kind === "rows" || spec.kind === "words") return <Rows spec={spec} value={value} set={set} />;
  // text and date
  const text = String(value ?? "");
  return (
    <Field label={label} counter={spec.kind === "text" ? `${text.length}/${max}` : undefined}>
      <TextInput value={text} onChange={(e) => set(typed(e.target.value, spec.upper ?? false))} />
    </Field>
  );
}

/** The lines of a figure (pairs, moments, sizes, parts), within the limits the server gives. */
function Rows({ spec, value, set }: { spec: FieldSpec; value: unknown; set: (next: unknown) => void }) {
  const words = spec.kind === "words";
  const columns: Column[] = words ? [{ name: "word", label: "Mot", kind: "text", upper: true, choices: [] }] : (spec.columns ?? []);
  const stored = (value as (Row | string)[] | undefined) ?? [];
  const blank = (): Row =>
    Object.fromEntries(columns.map((c) => [c.name, c.kind === "number" ? 1 : c.kind === "sign" ? "=" : ""]));
  const rows: Row[] = stored.map((r) => (typeof r === "string" ? { word: r } : r));
  while (rows.length < (spec.min_rows ?? 0)) rows.push(blank());
  const send = (next: Row[]) => set(words ? next.map((r) => String(r.word)) : next);
  const edit = (at: number, name: string, v: string | number) =>
    send(rows.map((r, i) => (i === at ? { ...r, [name]: v } : r)));
  return (
    <fieldset className="diagram-rows">
      <legend>{spec.label}</legend>
      {rows.map((row, at) => (
        <div className="diagram-row" key={at}>
          {columns.map((c) => {
            const name = `${spec.label} ${at + 1} : ${c.label.toLowerCase()}`;
            const cell = row[c.name] ?? "";
            if (c.kind === "sign")
              return (
                <Select key={c.name} aria-label={name} value={String(cell)} onChange={(e) => edit(at, c.name, e.target.value)}>
                  {(c.choices ?? []).map((choice) => (
                    <option key={choice.value} value={choice.value}>
                      {choice.label}
                    </option>
                  ))}
                </Select>
              );
            const Input = c.kind === "number" ? NumberInput : TextInput;
            return (
              <Input
                key={c.name}
                aria-label={name}
                placeholder={c.label}
                value={cell}
                onChange={(e) =>
                  edit(
                    at,
                    c.name,
                    c.kind === "number"
                      ? Number(e.target.value) || 0
                      : c.upper
                        ? e.target.value.toLocaleUpperCase("fr")
                        : e.target.value,
                  )
                }
              />
            );
          })}
          {rows.length > (spec.min_rows ?? 0) ? (
            <Button size="small" aria-label={`Retirer la ligne ${at + 1} de « ${spec.label} »`} onClick={() => send(rows.filter((_, i) => i !== at))}>
              Retirer
            </Button>
          ) : null}
        </div>
      ))}
      {rows.length < (spec.max_rows ?? 0) ? (
        <Button size="small" onClick={() => send([...rows, blank()])}>
          Ajouter une ligne
        </Button>
      ) : null}
    </fieldset>
  );
}
