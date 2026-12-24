import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SettingsFormSection } from "../features/settings/SettingsFormSection";

test("the settings form is generated from the schema, with French labels and translated errors", async () => {
  const form = {
    json_schema: {
      properties: { use_elevenlabs: { type: "boolean" }, voice: { $ref: "#/$defs/V" } },
      $defs: { V: { type: "object", properties: { speed: { type: "number" } } } },
    },
    sections: { general: ["Général", ""], voice: ["Voix", "Changer un réglage de voix refait toute la prise."] },
    labels: { "voice.speed": ["Vitesse", "1.0 = normale"] },
    hidden: [],
    values: { use_elevenlabs: true, voice: { speed: 1 } },
    defaults: { use_elevenlabs: true, voice: { speed: 1 } },
    choices: {},
    show_when: {},
    pinned: {},
  };
  const saved: unknown[] = [];
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "PUT") {
      saved.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify({ detail: ["voice.speed : nombre attendu"] }), { status: 422 });
    }
    return new Response(JSON.stringify(form), { status: 200 });
  }) as typeof fetch;
  render(<SettingsFormSection />);
  const speed = await screen.findByLabelText("Vitesse");
  await userEvent.clear(speed);
  await userEvent.type(speed, "1,1");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer les réglages" }));
  await waitFor(() => expect(saved).toEqual([{ values: { use_elevenlabs: true, voice: { speed: 1.1 } } }]));
  expect(await screen.findByText("voice.speed : nombre attendu")).toBeTruthy();
});
