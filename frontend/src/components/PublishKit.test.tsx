import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { PublishKit as Kit } from "../api/client";
import { PublishKit, copyText } from "./PublishKit";

function platform(name: string, label: string, extra: object = {}) {
  return {
    platform: name,
    label,
    upload_url: `https://upload.example/${name}`,
    upload_hint: "Importer",
    texts: [{ id: "caption", label: "Légende", text: `Texte ${name}`, length: 10, limit: 2200 }],
    reminders: [{ id: "ai", text: "Déclaration IA" }],
    warnings: [],
    published: null,
    ...extra,
  };
}

const kit: Kit = {
  run: "r",
  ready: true,
  blocker: null,
  video: { path: "final.mp4", version: "1" },
  title: "Titre",
  platforms: [
    platform("youtube", "YouTube Shorts", { warnings: ["Le titre : 120 caractères"] }),
    platform("tiktok", "TikTok"),
    platform("instagram", "Instagram Reels", {
      published: { platform: "instagram", url: "https://www.instagram.com/reel/x/", at: "", status: "publiée", method: "manual" },
    }),
  ],
  cover: {
    scene: 1,
    default_scene: 1,
    candidates: [
      { scene: 0, text: "a", image: { path: "visuals/scene_00.png", version: "1" } },
      { scene: 1, text: "b", image: { path: "visuals/scene_01.png", version: "1" } },
    ],
    exported: null,
  },
};

function mockFetch(calls: { url: string; init?: RequestInit }[], next: Kit = kit) {
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    if (String(url) === "/api/clipboard") return new Response(JSON.stringify({ ok: true, done: true, detail: "" }));
    if (String(url) === "/api/open-url") return new Response(JSON.stringify({ ok: true, done: true, detail: "" }));
    if (String(url).endsWith("/reveal")) return new Response(JSON.stringify({ ok: true, done: true, detail: "" }));
    if (init?.method === "POST" && String(url).includes("/published/") && JSON.parse(String(init.body)).url === "https://bad") {
      return new Response(JSON.stringify({ detail: "Ce lien n'est pas une adresse https://" }), { status: 422 });
    }
    return new Response(JSON.stringify(next), { status: 200 });
  }) as typeof fetch;
}

test("three platform cards with copy, open, Finder, mark and cancel", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls);
  render(<PublishKit run="r" />);
  const youtube = (await screen.findByRole("heading", { name: "YouTube Shorts" })).closest(".platform-kit") as HTMLElement;
  expect(screen.getByRole("heading", { name: "TikTok" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Instagram Reels" })).toBeTruthy();
  expect(within(youtube).getByText("Le titre : 120 caractères")).toBeTruthy();
  expect(within(youtube).getByText("Texte youtube")).toBeTruthy();

  await userEvent.click(within(youtube).getByRole("button", { name: "Copier" }));
  expect(await within(youtube).findByRole("button", { name: /Copié/ })).toBeTruthy();
  const copy = calls.find((c) => c.url === "/api/clipboard");
  expect(JSON.parse(String(copy?.init?.body))).toEqual({ text: "Texte youtube" });

  await userEvent.click(within(youtube).getByRole("button", { name: "Ouvrir la page d'envoi" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/open-url")).toBe(true));
  expect(JSON.parse(String(calls.find((c) => c.url === "/api/open-url")?.init?.body))).toEqual({
    url: "https://upload.example/youtube",
    run: "r",
  });
  await userEvent.click(within(youtube).getByRole("button", { name: "Afficher dans le Finder" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/runs/r/reveal")).toBe(true));

  expect(within(youtube).getByRole("checkbox", { name: /Déclaration IA/ })).toBeTruthy();
  await userEvent.type(within(youtube).getByPlaceholderText("https://…"), "https://youtu.be/x");
  await userEvent.click(within(youtube).getByRole("button", { name: "Marquer comme publiée" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/runs/r/published/youtube")).toBe(true));
  const mark = calls.find((c) => c.url === "/api/runs/r/published/youtube");
  expect(mark?.init?.method).toBe("POST");
  expect(JSON.parse(String(mark?.init?.body))).toEqual({ url: "https://youtu.be/x" });

  const instagram = screen.getByRole("heading", { name: "Instagram Reels" }).closest(".platform-kit") as HTMLElement;
  expect(within(instagram).getByText("https://www.instagram.com/reel/x/")).toBeTruthy();
  await userEvent.click(within(instagram).getByRole("button", { name: "Annuler" }));
  await waitFor(() =>
    expect(calls.some((c) => c.url === "/api/runs/r/published/instagram" && c.init?.method === "DELETE")).toBe(true),
  );
});

test("a refused link shows the French message", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls);
  render(<PublishKit run="r" />);
  const tiktok = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  await userEvent.type(within(tiktok).getByPlaceholderText("https://…"), "https://bad");
  await userEvent.click(within(tiktok).getByRole("button", { name: "Marquer comme publiée" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByText(/n'est pas une adresse https/)).toBeTruthy();
});

test("the cover can be picked among the key frames", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls);
  render(<PublishKit run="r" />);
  await screen.findByText("Couverture");
  const pressed = screen.getAllByRole("button", { pressed: true });
  expect(pressed).toHaveLength(1);
  await userEvent.click(screen.getByRole("img", { name: "Scène 1" }));
  const put = calls.find((c) => c.url === "/api/runs/r/cover");
  expect(JSON.parse(String(put?.init?.body))).toEqual({ scene: 0 });
});

test("a run not assembled shows why, with no card", async () => {
  mockFetch([], { ...kit, ready: false, blocker: "La vidéo n'est pas encore assemblée.", platforms: [] });
  render(<PublishKit run="r" />);
  expect(await screen.findByText("La vidéo n'est pas encore assemblée.")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "TikTok" })).toBeNull();
});

test("copyText falls back to the browser when the app cannot copy", async () => {
  const write = vi.fn(async () => undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
  globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ ok: true, done: false, detail: "navigateur" }))) as typeof fetch;
  expect(await copyText("abc")).toBe(true);
  expect(write).toHaveBeenCalledWith("abc");
});
