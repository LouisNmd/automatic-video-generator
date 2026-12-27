import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SceneView, ScenePrompt } from "../../api/client";
import { ImagePlan } from "./ScenePlan";
import { typed } from "../../shared/drafts";

const scene = { index: 0, shot: { frame: "A desk.", characters: [], camera: "static", light: "" } } as unknown as SceneView;
const fields = (french: boolean) => [
  { id: "frame", label: "Description de cette image", text: "A desk.", french: french ? "Un bureau." : null },
  { id: "decor", label: "Décor", text: "A room.", french: french ? "Une pièce." : null },
];
const sent = (more: Partial<ScenePrompt> = {}) => ({
  common: "STYLE.", prompt: "STYLE. A desk.", note: null, plan_label: "Décor vivant", fields: fields(false),
  sends_characters: false, sends_camera: true, sends_light: true, dropped: false, proposal: null, proposal_outdated: false, ...more,
});

let calls: { path: string; method: string; body: unknown }[] = [];
const asked = vi.fn();
const saved = vi.fn(async () => {});

function show(answer: unknown, shown: SceneView = scene) {
  calls = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url), "http://localhost").pathname;
    const method = init?.method ?? "GET";
    if (method !== "GET") calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (method === "DELETE") return new Response(null, { status: 204 });
    return new Response(JSON.stringify(path.endsWith("/prompt") ? answer : {}));
  }) as typeof fetch;
  render(
    <ImagePlan base="/api/runs/r1" scene={shown} busy={false} version="v1" cast={[{ id: "a", name: "Ada" }] as never}
      onSave={saved} draftKey="r1:0" onAsk={asked} onSaved={() => {}} />,
  );
}

afterEach(() => {
  cleanup();
  typed.clear();
  asked.mockClear();
  saved.mockClear();
});

describe("the texts of an image (#391)", () => {
  it("shows the texts of the plan, saves the decor and hides what is not sent", async () => {
    show(sent());
    const decor = await screen.findByRole("textbox", { name: "Décor de la scène 1" });
    expect(screen.getByRole("textbox", { name: "Description de l'image de la scène 1" })).toBeTruthy();
    expect(screen.queryByRole("group", { name: /Personnages présents/ })).toBeNull();
    await userEvent.clear(decor);
    await userEvent.type(decor, "A cellar.");
    await userEvent.tab();
    expect(saved).toHaveBeenCalledWith({ decor: "A cellar." });
    await userEvent.click(screen.getByRole("button", { name: "Voir en français" }));
    expect(asked).toHaveBeenCalledWith("Voir en français", { action: "to_french" });
  });

  it("asks a rewrite, and a translation of an edited French text", async () => {
    show(sent({ fields: fields(true) as ScenePrompt["fields"] }));
    const decor = await screen.findByRole("textbox", { name: "Décor de la scène 1" });
    expect((decor as HTMLTextAreaElement).value).toBe("Une pièce.");
    expect(screen.queryByRole("button", { name: "Voir en français" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Traduire" })).toBeNull();
    await userEvent.clear(decor);
    await userEvent.type(decor, "Une cave.");
    await userEvent.click(screen.getByRole("button", { name: "Traduire" }));
    expect(asked).toHaveBeenLastCalledWith("Traduire la description en anglais", { action: "from_french", french: { decor: "Une cave." } });
    await userEvent.type(screen.getByRole("textbox", { name: /Consigne de réécriture/ }), "plus sombre");
    await userEvent.click(screen.getByRole("button", { name: "Réécrire la description" }));
    expect(asked).toHaveBeenLastCalledWith("Réécrire la description", { action: "rewrite", instructions: "plus sombre" });
    expect(saved).not.toHaveBeenCalled();
  });

  const proposal = {
    instructions: "plus sombre",
    fingerprint: "f",
    fields: [{ id: "decor", label: "Décor", before: "A room.", after: "A dark room.", before_fr: "Une pièce.", after_fr: "Une pièce sombre." }],
  } as ScenePrompt["proposal"];

  it("shows before and after in French, and writes only on « Accepter »", async () => {
    show(sent({ proposal }));
    const card = await screen.findByRole("region", { name: "Proposition pour l'image de la scène 1" });
    expect(within(card).getByText("Avant : Une pièce.")).toBeTruthy();
    expect(within(card).getByText("Après : Une pièce sombre.")).toBeTruthy();
    expect(calls).toEqual([]);
    await userEvent.click(within(card).getByRole("button", { name: "Accepter" }));
    await waitFor(() => expect(calls.map((c) => [c.method, c.path])).toEqual([["POST", "/api/runs/r1/scenes/0/image-text/accept"]]));
    expect((await screen.findByRole("status")).textContent).toContain("ne change pas tant que vous ne la redessinez pas");
  });

  it.each([
    ["restored", /Version remise en place par vous/],
    ["archive", /Image d'archive/],
    ["generated", null],
  ])("says where a « %s » image comes from (#507)", async (kind, sentence) => {
    show(sent({ proposal }), { ...scene, image_kind: kind } as SceneView);
    await screen.findByRole("region", { name: "Proposition pour l'image de la scène 1" });
    expect(screen.queryByText(/déposée à la main/)).toBeNull();
    if (sentence) expect(screen.getByText(sentence)).toBeTruthy();
    else expect(screen.queryByText(/remise en place|Image d'archive/)).toBeNull();
  });

  it("can only refuse an outdated proposal", async () => {
    show(sent({ proposal, proposal_outdated: true, dropped: true }));
    const card = await screen.findByRole("region", { name: "Proposition pour l'image de la scène 1" });
    expect(within(card).queryByRole("button", { name: "Accepter" })).toBeNull();
    expect(screen.getByText(/Image déposée à la main/)).toBeTruthy();
    await userEvent.click(within(card).getByRole("button", { name: "Refuser" }));
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(["DELETE"]));
  });
});
