import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { ConfirmProvider } from "../../shared/Confirm";
import { HookPanel } from "./HookPanel";

const entry = (id: number, text: string, extra: Record<string, unknown> = {}) => ({
  id,
  source: "new",
  text,
  family: "defies_sense",
  form: "statement",
  shot: { frame: "A man", motion: "He walks", characters: [], camera: "static", light: "dawn" },
  staging: {},
  sound: "",
  sound_fr: "des vagues",
  image_fr: "Un homme tient une clé de fer.",
  open_question: "Pourquoi garde-t-il cette clé ?",
  answered_in_scene: 3,
  edits: [],
  status: "finalist",
  reasons: [],
  ...extra,
});

const edits = [
  { index: 0, scene: 2, before: "a", after: "b", essential: true, applicable: true, scene_text: "Il part.", new_scene_text: "Il cache la clé." },
  { index: 1, scene: 3, before: "c", after: "d", essential: false, applicable: true, scene_text: "Il revient.", new_scene_text: "Il rentre." },
];

const baseView = {
  enabled: true,
  found: true,
  weak_subject: false,
  reason: "",
  warnings: [],
  current: "Un roi pose sa plume.",
  finalists: [
    { entry: entry(1, "Il garde la clé."), recipe: "lit_character", recipe_label: "Personnage éclairé", edit_count: 2, essential_count: 1, edits },
    { entry: entry(2, "Pourquoi cette clé ?", { form: "question", family: "mysterious_object" }), recipe: "lit_character", recipe_label: "Personnage éclairé", edit_count: 0, essential_count: 0, edits: [] },
  ],
  current_card: { entry: entry(0, "Un roi pose sa plume.", { source: "current", family: "current" }), recipe: "lit_character", recipe_label: "Personnage éclairé", edit_count: 0, essential_count: 0, edits: [] },
  others: [{ ...entry(5, "En 1896, il part.", { status: "refused", reasons: ["contient une année"] }) }],
  previous: [],
  choice: null,
  reverification: { status: "none", scenes: [], problems: [] },
  can_revert: false,
};

type Handler = (url: string, body: Record<string, unknown> | null) => Response | undefined;

function serve(view: Record<string, unknown>, handler: Handler = () => undefined) {
  const calls: { url: string; method: string; body: Record<string, unknown> | null }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    calls.push({ url: String(url), method: init?.method ?? "GET", body });
    const custom = handler(String(url), body);
    if (custom) return custom;
    if (String(url).endsWith("/preview"))
      return new Response(JSON.stringify({ words: 3, max_words: 9, check: { valid: true, duration: 41.2, problems: [] }, warnings: [], changed_scenes: [] }), { status: 200 });
    return new Response(JSON.stringify(view), { status: 200 });
  }) as typeof fetch;
  return calls;
}

const props = (extra: Partial<Parameters<typeof HookPanel>[0]> = {}) => ({
  run: "run1",
  busy: false,
  version: 1,
  beforeSave: async () => true,
  changed: vi.fn(),
  search: vi.fn(),
  keep: vi.fn(),
  ...extra,
});

const show = (p = props()) => {
  render(
    <ConfirmProvider>
      <HookPanel {...p} />
    </ConfirmProvider>,
  );
  return p;
};

afterEach(() => vi.restoreAllMocks());

test("the cards show the sentence, the image, the plan type, the noise, the question and the edit count", async () => {
  serve(baseView);
  show();
  expect(await screen.findByText("Il garde la clé.")).toBeTruthy();
  expect(screen.getAllByText("Un homme tient une clé de fer.").length).toBe(3);
  expect(screen.getAllByText("Personnage éclairé").length).toBe(3);
  expect(screen.getAllByText("des vagues").length).toBe(3);
  expect(screen.getAllByText("Pourquoi garde-t-il cette clé ?").length).toBe(3);
  expect(screen.getByText("2 dont 1 indispensable")).toBeTruthy();
  expect(screen.getByText("Accroche actuelle")).toBeTruthy();
  expect(screen.getByText("Candidates écartées (1)")).toBeTruthy();
  expect(screen.queryByText(/Suite de la scène 1/)).toBeNull();
});

test("choosing shows the edits before and after, the words and the duration from the API", async () => {
  const calls = serve(baseView);
  show();
  await userEvent.click(await screen.findByRole("radio", { name: /Il garde la clé\./ }));
  expect(await screen.findByText(/3 mots \(9 au plus\)/)).toBeTruthy();
  expect(screen.getByText(/41 s/)).toBeTruthy();
  expect(screen.getByText("Il part.")).toBeTruthy();
  expect(screen.getByText("Il cache la clé.")).toBeTruthy();
  expect(screen.getByText(/Indispensable/)).toBeTruthy();
  expect(calls.some((c) => c.url.endsWith("/hook/preview"))).toBe(true);
});

test("refusing an edit is sent to the server, which says whether the finalist can still be taken", async () => {
  const calls = serve(baseView, (url, body) => {
    if (url.endsWith("/preview") && (body?.accepted_edits as number[]).length === 1 && (body?.accepted_edits as number[])[0] === 1)
      return new Response(JSON.stringify({ detail: "La retouche de la scène 3 est indispensable : cette accroche ne peut pas être prise sans elle." }), { status: 422 });
    return undefined;
  });
  show();
  await userEvent.click(await screen.findByRole("radio", { name: /Il garde la clé\./ }));
  const group = await screen.findByRole("group", { name: "Retouche de la scène 3" });
  await userEvent.click(within(group).getByRole("button", { name: "Refuser" }));
  expect((await screen.findByRole("alert")).textContent).toContain("indispensable");
  expect((screen.getByRole("button", { name: "Choisir cette accroche" }) as HTMLButtonElement).disabled).toBe(true);
  // A refused optional edit is fine.
  const other = screen.getByRole("group", { name: "Retouche de la scène 4" });
  await userEvent.click(within(group).getByRole("button", { name: "Accepter" }));
  await userEvent.click(within(other).getByRole("button", { name: "Refuser" }));
  await waitFor(() => expect((screen.getByRole("button", { name: "Choisir cette accroche" }) as HTMLButtonElement).disabled).toBe(false));
  expect(calls.filter((c) => c.url.endsWith("/preview")).length).toBeGreaterThan(2);
});

test("a rewritten sentence is sent as the person's own wording", async () => {
  const calls = serve(baseView);
  const p = show();
  await userEvent.click(await screen.findByRole("radio", { name: /Il garde la clé\./ }));
  const input = await screen.findByLabelText("Phrase d'accroche");
  await userEvent.clear(input);
  await userEvent.type(input, "Il garde une clé.");
  await userEvent.click(screen.getByRole("button", { name: "Choisir cette accroche" }));
  await waitFor(() => expect(p.changed).toHaveBeenCalled());
  const put = calls.find((c) => c.method === "PUT");
  expect(put?.url).toContain("/hook/choice");
  expect(put?.body).toMatchObject({ kind: "edited", entry_id: 1, text: "Il garde une clé.", accepted_edits: [0, 1] });
});

test("keeping the current hook sends no text and asks nothing paid", async () => {
  const calls = serve(baseView);
  const p = show();
  await userEvent.click(await screen.findByRole("radio", { name: /Garder l'accroche actuelle/ }));
  await userEvent.click(screen.getByRole("button", { name: "Garder l'accroche actuelle" }));
  await waitFor(() => expect(p.changed).toHaveBeenCalled());
  expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ kind: "current", entry_id: null });
});

test("a refused save warning cancels the choice", async () => {
  const calls = serve(baseView);
  show(props({ beforeSave: async () => false }));
  await userEvent.click(await screen.findByRole("radio", { name: /Pourquoi cette clé/ }));
  await userEvent.click(screen.getByRole("button", { name: "Choisir cette accroche" }));
  expect(calls.some((c) => c.method === "PUT")).toBe(false);
});

test("a contested recheck shows the scene and the cause, and keeping the text is explicit", async () => {
  const view = {
    ...baseView,
    choice: { kind: "finalist", text: "Il garde la clé.", warnings: [], changed_scenes: [0, 2], accepted_edits: [0], refused_edits: [], family: "x", form: "statement", kept_current: false },
    reverification: { status: "contested", scenes: [0, 2], problems: ["Scène 1 : « Il garde la clé » est fausse. Aucune source."] },
    can_revert: true,
  };
  serve(view);
  const p = show();
  expect((await screen.findByRole("alert")).textContent).toContain("Scène 1");
  await userEvent.click(screen.getByRole("button", { name: "Maintenir le texte" }));
  expect(p.keep).toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Revenir au texte d'avant" })).toBeTruthy();
});

test("rechecking the changed scenes needs the cost to be confirmed", async () => {
  const view = {
    ...baseView,
    choice: { kind: "finalist", text: "Il garde la clé.", warnings: [], changed_scenes: [0], accepted_edits: [], refused_edits: [], family: "x", form: "statement", kept_current: false },
    reverification: { status: "pending", scenes: [0], problems: [] },
  };
  const plan = { action: "stage factcheck", items: [{ step: "factcheck", label: "Vérification des faits : 1 scène(s) sur 5", count: 1, usd_low: 0.01, usd_high: 0.02 }], usd_low: 0.01, usd_high: 0.02, paid: true, notes: [], warnings: [], scenes: [] };
  const calls = serve(view, (url, body) => {
    if (!url.endsWith("/hook/reverify")) return undefined;
    return body?.confirmed ? new Response(JSON.stringify({ id: "job9" }), { status: 200 }) : new Response(JSON.stringify({ detail: "Action payante", plan }), { status: 409 });
  });
  const p = show();
  await userEvent.click(await screen.findByRole("button", { name: /Revérifier les scènes modifiées \(1\)/ }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("1 scène(s) sur 5");
  expect(calls.filter((c) => c.url.endsWith("/hook/reverify")).length).toBe(1);
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  await waitFor(() => expect(p.changed).toHaveBeenCalledWith({ id: "job9" }));
});

test("a finalist already checked asks nothing", async () => {
  serve({
    ...baseView,
    choice: { kind: "finalist", text: "Il garde la clé.", warnings: [], changed_scenes: [0], accepted_edits: [], refused_edits: [], family: "x", form: "statement", kept_current: false },
    reverification: { status: "ok", scenes: [0], problems: [] },
  });
  show();
  expect(await screen.findByText("Faits déjà vérifiés : rien à relancer.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /érifier/ })).toBeNull();
});

test("the person's own sentence is kept unverified, and checking it is offered with its price", async () => {
  serve({
    ...baseView,
    choice: { kind: "edited", text: "Il garde la clé.", warnings: [], changed_scenes: [0], accepted_edits: [], refused_edits: [], family: "x", form: "statement", kept_current: false },
    reverification: { status: "own_words", scenes: [0], problems: [] },
    check_usd: 0.02,
  });
  show();
  const button = await screen.findByRole("button", { name: /Vérifier cette phrase · / });
  expect(button.className).not.toContain("primary");
  expect(screen.getByText(/non vérifiée/)).toBeTruthy();
});

test("a weak subject is a warning with the reason, and the current hook can still be kept", async () => {
  serve({ ...baseView, weak_subject: true, reason: "Aucune accroche ne tient.", finalists: [], current_card: null });
  show();
  expect((await screen.findByText(/Aucune accroche ne tient\./)).closest("[role=status]")).toBeTruthy();
  expect(screen.getByText(/Aucune finaliste/)).toBeTruthy();
  expect(screen.getByRole("radio", { name: /Garder l'accroche actuelle/ })).toBeTruthy();
});

test("no search yet: the person can search or keep the current hook; the search asks the page for the confirmation", async () => {
  serve({ ...baseView, found: false, finalists: [], current_card: null, others: [] });
  const p = show();
  await userEvent.click(await screen.findByRole("button", { name: "Chercher des accroches" }));
  expect(p.search).toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Garder l'accroche actuelle" })).toBeTruthy();
});

test("a new search offers the earlier finalists to look at again", async () => {
  serve({ ...baseView, previous: [[entry(7, "Une ancienne accroche.")]] });
  const p = show();
  await userEvent.click(await screen.findByRole("button", { name: "Proposer d'autres accroches" }));
  expect(p.search).toHaveBeenCalled();
  expect(screen.getByText("Finalistes des recherches précédentes (1)")).toBeTruthy();
});

test("with the engine switched off the stage says nothing changes", async () => {
  serve({ ...baseView, enabled: false });
  show();
  expect((await screen.findByText(/désactivée/)).textContent).toContain("garde son accroche actuelle");
});

test("nothing can be chosen while a task runs", async () => {
  serve(baseView);
  show(props({ busy: true }));
  await screen.findByText("Il garde la clé.");
  expect(screen.getByRole("radio", { name: /Il garde la clé\./ }).matches(":disabled")).toBe(true);
});

test("the current hook keeps its mark, and what follows in scene 1 is shown only when there is some (#312)", async () => {
  serve({ ...baseView, current: "Qui repose ici ?", rest: "La réponse est gravée." });
  show();
  expect(await screen.findByText("« Qui repose ici ? »")).toBeTruthy();
  expect(screen.getByText("Suite de la scène 1 : « La réponse est gravée. »")).toBeTruthy();
});

test("a card shows the passage of the script the hook rests on", async () => {
  const [first] = baseView.finalists;
  const script_evidence = { scene: 1, passage: "il cache la clé" };
  serve({ ...baseView, finalists: [{ ...first, entry: { ...first.entry, script_evidence } }] });
  show();
  expect(await screen.findByText("Dans le script (scène 2)")).toBeTruthy();
  expect(screen.getByText("« il cache la clé »")).toBeTruthy();
});
