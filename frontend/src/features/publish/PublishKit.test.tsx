import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { PublishKit as Kit } from "../../api/client";
import { PublishKit } from "./PublishKit";
import { copyText } from "../../shared/copy";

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
    sources: 0,
    ...extra,
  };
}

const kit: Kit = {
  run: "r",
  ready: true,
  blocker: null,
  video: { path: "final.mp4", version: "1" },
  title: "Titre",
  sources_wanted: true,
  sources_note: "",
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
    up_to_date: false,
    style: null,
    used_style: null,
    text: null,
    proposed_text: "Un rayon de lumière",
    strong_line: null,
    lines: ["UN RAYON", "DE LUMIÈRE"],
    outline: true,
    note: "",
    warning: "",
    models_ready: true,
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
  await userEvent.click(screen.getByRole("button", { name: "Afficher la vidéo dans le Finder" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/runs/r/reveal")).toBe(true));

  expect(within(youtube).getByRole("checkbox", { name: /Déclaration IA/ })).toBeTruthy();
  await userEvent.type(within(youtube).getByPlaceholderText("https://…"), "https://youtu.be/x");
  await userEvent.click(within(youtube).getByRole("button", { name: "C'est publié" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/runs/r/published/youtube")).toBe(true));
  const mark = calls.find((c) => c.url === "/api/runs/r/published/youtube");
  expect(mark?.init?.method).toBe("POST");
  expect(JSON.parse(String(mark?.init?.body))).toEqual({ url: "https://youtu.be/x" });

  const instagram = screen.getByRole("heading", { name: "Instagram Reels" }).closest(".platform-kit") as HTMLElement;
  expect(within(instagram).getByText(/Publiée/)).toBeTruthy();
  expect(within(instagram).getByRole("link", { name: "Voir la vidéo publiée" })).toBeTruthy();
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
  await userEvent.click(within(tiktok).getByRole("button", { name: "C'est publié" }));
  const alert = await within(tiktok).findByRole("alert");
  expect(alert.textContent).toMatch(/n'est pas une adresse https/);
  // The message is next to the field it is about, inside the platform's column.
  expect(alert.closest(".platform-kit")).toBe(tiktok);
});

test("the thumbnail is made from the choices, on one button", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify(init?.method === "PUT" ? { kit, job: null } : kit));
  }) as typeof fetch;
  render(<PublishKit run="r" />);
  await screen.findByRole("heading", { name: "Miniature" });
  await userEvent.click(screen.getByRole("img", { name: "Scène 1" }));
  await userEvent.click(screen.getByRole("button", { name: "Gros plan, titre en bas" }));
  await userEvent.click(screen.getByRole("button", { name: "UN RAYON" }));
  expect(calls.filter((c) => c.url === "/api/runs/r/cover")).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Créer la miniature" }));
  const put = calls.find((c) => c.url === "/api/runs/r/cover");
  expect(JSON.parse(String(put?.init?.body))).toEqual({ scene: 0, style: "C", text: null, strong_line: 0, outline: true });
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
  expect(await copyText("é œ — 🎬")).toBe(true);
  expect(write).toHaveBeenCalledWith("é œ — 🎬");
});


test("the work order of a platform: texts, reminders, upload page, then « C'est publié »", async () => {
  mockFetch([]);
  render(<PublishKit run="r" />);
  const tiktok = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  const steps = within(tiktok).getAllByRole("heading", { level: 5 }).map((h) => h.textContent);
  expect(steps).toEqual(["1. Textes à copier", "2. Avant l'envoi", "3. Envoi", "4. Une fois publiée"]);
  expect(within(tiktok).getByRole("button", { name: "Ouvrir la page d'envoi" }).className).not.toContain("primary");
});

test("progress follows the published platforms, and a published one folds with its texts one click away", async () => {
  mockFetch([]);
  const { unmount } = render(<PublishKit run="r" />);
  expect(await screen.findByText("1 sur 3 faite")).toBeTruthy();
  const instagram = screen.getByRole("heading", { name: "Instagram Reels" }).closest(".platform-kit") as HTMLElement;
  expect(within(instagram).queryByRole("button", { name: "Ouvrir la page d'envoi" })).toBeNull();
  expect(within(instagram).queryByPlaceholderText("https://…")).toBeNull();
  expect(within(instagram).getByText("Voir les textes").closest("details")?.hasAttribute("open")).toBe(false);
  unmount();
  const none: Kit = { ...kit, platforms: (kit.platforms ?? []).map((p) => ({ ...p, published: null })) };
  mockFetch([], none);
  render(<PublishKit run="r" />);
  expect(await screen.findByText("0 sur 3 faite")).toBeTruthy();
  cleanup();
  const all: Kit = { ...kit, platforms: (kit.platforms ?? []).map((p) => ({ ...p, published: { platform: p.platform, url: "", at: "2026-12-14T10:00:00+01:00", status: "publiée", method: "manual" } })) };
  mockFetch([], all);
  render(<PublishKit run="r" />);
  expect(await screen.findByText("3 sur 3 faites")).toBeTruthy();
  expect(screen.getAllByText("Publiée le 14/12")).toHaveLength(3);
});

test("the ticks of the reminders stay for this video in the browser, never in the run", async () => {
  window.localStorage.clear();
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls);
  const { unmount } = render(<PublishKit run="r" />);
  const tiktok = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  await userEvent.click(within(tiktok).getByRole("checkbox", { name: /Déclaration IA/ }));
  expect(JSON.parse(window.localStorage.getItem("reminders:r:tiktok") ?? "{}")).toEqual({ ai: true });
  unmount();
  render(<PublishKit run="r" />);
  const again = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  expect((within(again).getByRole("checkbox", { name: /Déclaration IA/ }) as HTMLInputElement).checked).toBe(true);
  expect(calls.every((c) => !c.init?.method || c.init.method === "GET")).toBe(true);
});

test("a storage that refuses does not break the reminders", async () => {
  const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("denied");
  });
  const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("denied");
  });
  mockFetch([]);
  render(<PublishKit run="r" />);
  const tiktok = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  const box = within(tiktok).getByRole("checkbox", { name: /Déclaration IA/ }) as HTMLInputElement;
  await userEvent.click(box);
  expect(box.checked).toBe(true);
  get.mockRestore();
  set.mockRestore();
});

test("a copy that fails says so and the text stays selectable", async () => {
  mockFetch([]);
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL) => {
    if (String(url) === "/api/clipboard") return new Response(JSON.stringify({ ok: false, done: false, detail: "pbcopy absent" }));
    return new Response(JSON.stringify(kit));
  }) as typeof fetch;
  Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => Promise.reject(new Error("no"))) }, configurable: true });
  render(<PublishKit run="r" />);
  const tiktok = (await screen.findByRole("heading", { name: "TikTok" })).closest(".platform-kit") as HTMLElement;
  await userEvent.click(within(tiktok).getByRole("button", { name: "Copier" }));
  expect(await within(tiktok).findByRole("button", { name: /Copie impossible : sélectionnez le texte/ })).toBeTruthy();
  expect(within(tiktok).getByText("Texte tiktok").tagName).toBe("PRE");
});

test("the video and the thumbnail can be shown in the Finder from the top", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls, { ...kit, cover: { ...kit.cover!, exported: { path: "cover.png", version: "1" } } });
  render(<PublishKit run="r" />);
  await userEvent.click(await screen.findByRole("button", { name: "Afficher la miniature dans le Finder" }));
  await waitFor(() => expect(calls.some((c) => c.url === "/api/runs/r/reveal")).toBe(true));
  expect(JSON.parse(String(calls.find((c) => c.url === "/api/runs/r/reveal")?.init?.body))).toEqual({ file: "cover" });
});

test("« Ajouter les sources » is checked by default, says why there are none, and can be unchecked (#503)", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  mockFetch(calls, { ...kit, sources_wanted: true, sources_note: "Pas de sources : raison." });
  const user = userEvent.setup();
  render(<PublishKit run="r" />);
  const box = await screen.findByRole("checkbox", { name: /Ajouter les sources/ });
  expect((box as HTMLInputElement).checked).toBe(true);
  expect(screen.getByText("Pas de sources : raison.")).toBeTruthy();
  await user.click(box);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith("/publish/sources") && c.init?.method === "PUT")).toBe(true));
});
