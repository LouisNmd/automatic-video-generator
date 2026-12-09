import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { PublishPreview } from "../api/client";
import { SettingsFormSection } from "../pages/SettingsFormSection";
import { PublishDialog } from "./PublishDialog";

const preview: PublishPreview = {
  run: "r",
  ready: true,
  blocker: null,
  video: { path: "final.mp4", version: "1" },
  title: "Le roi 👑",
  caption: "Description\n\n#histoire\n\nIllustrations et animations générées par IA.",
  description: "Description",
  hashtags: ["histoire"],
  platforms: [
    { platform: "youtube", label: "YouTube", default: true, ready: true, published_url: "https://youtu.be/x", published_at: "", warnings: ["Envoyée en privé"] },
    { platform: "tiktok", label: "TikTok", default: true, ready: true, published_url: null, published_at: null, warnings: ["Envoyée dans vos brouillons TikTok"] },
    { platform: "instagram", label: "Instagram", default: true, ready: false, published_url: null, published_at: null, warnings: ["Compte non connecté"] },
  ],
};

test("publishing sends only the chosen platforms, after the explicit click", async () => {
  const posts: unknown[] = [];
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify({ id: "job" }), { status: 200 });
    }
    return new Response(JSON.stringify(preview), { status: 200 });
  }) as typeof fetch;
  const started = vi.fn();
  render(<PublishDialog run="r" onClose={() => undefined} onStarted={started} />);
  expect(await screen.findByText(/Illustrations et animations générées par IA/)).toBeTruthy();
  expect(screen.getByText("Envoyée dans vos brouillons TikTok")).toBeTruthy();
  const instagram = screen.getByRole("checkbox", { name: "Instagram" }) as HTMLInputElement;
  expect(instagram.disabled).toBe(true);
  expect((screen.getByRole("checkbox", { name: "YouTube" }) as HTMLInputElement).checked).toBe(false); // already published
  expect(posts).toEqual([]);

  await userEvent.click(screen.getByRole("checkbox", { name: "YouTube" }));
  const button = screen.getByRole("button", { name: /Publier maintenant/ }) as HTMLButtonElement;
  expect(button.disabled).toBe(true); // republishing must be asked for explicitly
  await userEvent.click(screen.getByRole("checkbox", { name: /Republier/ }));
  await userEvent.click(button);
  await waitFor(() => expect(started).toHaveBeenCalled());
  expect(posts).toEqual([{ platforms: ["youtube", "tiktok"], force: true, confirmed: true }]);
});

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
