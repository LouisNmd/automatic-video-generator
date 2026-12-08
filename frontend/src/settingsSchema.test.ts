import { fieldsOf, getPath, parseInput, setPath, type JsonSchema } from "./settingsSchema";

const schema: JsonSchema = {
  properties: {
    use_elevenlabs: { type: "boolean" },
    anthropic_api_key: { type: "string" },
    voice: { $ref: "#/$defs/VoiceConfig" },
    clips: { $ref: "#/$defs/ClipsConfig" },
  },
  $defs: {
    VoiceConfig: { type: "object", properties: { speed: { type: "number" }, model: { enum: ["eleven_v4", "eleven_v3"] } } },
    ClipsConfig: {
      type: "object",
      properties: {
        sandai: { $ref: "#/$defs/Sand" },
        durations: { type: "array", items: { type: "integer" } },
        prices: { type: "object", additionalProperties: { type: "number" } },
      },
    },
    Sand: { type: "object", properties: { enhance_prompt: { anyOf: [{ type: "boolean" }, { type: "null" }] } } },
  },
};

test("fields are generated from the schema, secrets hidden", () => {
  const fields = fieldsOf(schema, schema, "", ["anthropic_api_key"]);
  expect(fields.map((f) => `${f.path}:${f.kind}`)).toEqual(["use_elevenlabs:boolean", "voice:group", "clips:group"]);
  const voice = fields[1].children!;
  expect(voice.map((f) => f.kind)).toEqual(["number", "select"]);
  expect(voice[1].options).toEqual(["eleven_v4", "eleven_v3"]);
  const clips = fields[2].children!;
  expect(clips[0].children![0]).toMatchObject({ path: "clips.sandai.enhance_prompt", kind: "boolean", nullable: true });
  expect(clips[1]).toMatchObject({ kind: "list", itemKind: "number" });
  expect(clips[2].kind).toBe("json");
});

test("values are read, written and parsed", () => {
  const values = { voice: { speed: 1 } };
  expect(getPath(values, "voice.speed")).toBe(1);
  expect(setPath(values, "voice.speed", 1.1)).toEqual({ voice: { speed: 1.1 } });
  expect(values.voice.speed).toBe(1);
  expect(parseInput({ path: "x", name: "x", kind: "number", nullable: false }, "1,2")).toBe(1.2);
  expect(parseInput({ path: "x", name: "x", kind: "list", nullable: false, itemKind: "number" }, "35, 50")).toEqual([35, 50]);
  expect(parseInput({ path: "x", name: "x", kind: "number", nullable: true }, "")).toBeNull();
});
