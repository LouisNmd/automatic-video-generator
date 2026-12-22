/** Turning the JSON schema of the engine's settings into form fields (no field is written by hand). */

export type JsonSchema = {
  "x-multiline"?: boolean;
  type?: string | string[];
  $ref?: string;
  anyOf?: JsonSchema[];
  properties?: Record<string, JsonSchema>;
  additionalProperties?: JsonSchema | boolean;
  items?: JsonSchema;
  enum?: unknown[];
  const?: unknown;
  default?: unknown;
  title?: string;
  description?: string;
  $defs?: Record<string, JsonSchema>;
};

export type FieldKind = "boolean" | "number" | "integer" | "text" | "select" | "list" | "group" | "json" | "multiline";

export interface Field {
  path: string;
  name: string;
  kind: FieldKind;
  nullable: boolean;
  options?: string[];
  itemKind?: "number" | "text";
  children?: Field[];
}

/** Follow `$ref` and unwrap `X | None` (anyOf with null). */
export function resolve(schema: JsonSchema, root: JsonSchema): { schema: JsonSchema; nullable: boolean } {
  let nullable = false;
  let current = schema;
  for (let guard = 0; guard < 10; guard++) {
    if (current.$ref) {
      const name = current.$ref.split("/").pop() ?? "";
      current = root.$defs?.[name] ?? {};
      continue;
    }
    if (current.anyOf) {
      const others = current.anyOf.filter((s) => s.type !== "null");
      nullable = nullable || others.length < current.anyOf.length;
      if (others.length === 1) {
        current = others[0];
        continue;
      }
    }
    break;
  }
  return { schema: current, nullable };
}

export function fieldsOf(schema: JsonSchema, root: JsonSchema, prefix = "", hidden: string[] = []): Field[] {
  const fields: Field[] = [];
  for (const [name, raw] of Object.entries(schema.properties ?? {})) {
    const path = prefix ? `${prefix}.${name}` : name;
    if (hidden.includes(path)) continue;
    const { schema: s, nullable } = resolve(raw, root);
    const type = Array.isArray(s.type) ? s.type[0] : s.type;
    let field: Field;
    if (s.enum) field = { path, name, kind: "select", nullable, options: s.enum.map(String) };
    else if (type === "boolean") field = { path, name, kind: "boolean", nullable };
    else if (type === "integer" || type === "number") field = { path, name, kind: type, nullable };
    else if (type === "array") {
      const item = resolve(s.items ?? {}, root).schema;
      const itemType = Array.isArray(item.type) ? item.type[0] : item.type;
      field = { path, name, kind: "list", nullable, itemKind: itemType === "number" || itemType === "integer" ? "number" : "text" };
    } else if (type === "object" && s.properties) {
      field = { path, name, kind: "group", nullable, children: fieldsOf(s, root, path, hidden) };
    } else if (type === "object") field = { path, name, kind: "json", nullable };
    else field = { path, name, kind: s["x-multiline"] ? "multiline" : "text", nullable };
    fields.push(field);
  }
  return fields;
}

export function getPath(values: Record<string, unknown>, path: string): unknown {
  return path.split(".").reduce<unknown>((node, part) => (node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined), values);
}

/** A copy of `values` with `path` set to `value`. */
export function setPath(values: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const [head, ...rest] = path.split(".");
  const copy = { ...values };
  copy[head] = rest.length ? setPath((values[head] as Record<string, unknown>) ?? {}, rest.join("."), value) : value;
  return copy;
}

/** Text typed in a field → the value to store (numbers parsed, lists split, empty → null when allowed). */
export function parseInput(field: Field, text: string): unknown {
  if (field.kind === "number" || field.kind === "integer") {
    if (text.trim() === "") return field.nullable ? null : text;
    const n = Number(text.replace(",", "."));
    return Number.isNaN(n) ? text : n;
  }
  if (field.kind === "list") {
    const parts = text.split(",").map((p) => p.trim()).filter(Boolean);
    return field.itemKind === "number" ? parts.map((p) => Number(p.replace(",", "."))) : parts;
  }
  if (field.kind === "text" && text === "" && field.nullable) return null;
  return text;
}
