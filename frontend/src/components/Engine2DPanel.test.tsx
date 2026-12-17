import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "./Confirm";
import { Engine2DPanel, MarkBoard, sceneList } from "./Engine2DPanel";

const layer = (id: string, extra: Record<string, unknown> = {}) => ({
  id,
  kind: "decor",
  status: "accepted",
  reasons: [],
  file: `visuals/layers/${id}.png`,
  version: "1",
  scenes: [1],
  reused_in: [],
  counted_at: 1,
  partner: null,
  marks: [],
  to_check: [],
  ...extra,
});

const option = (recipe: string, label: string, extra: Record<string, unknown> = {}) => ({
  recipe,
  label,
  current: false,
  automatic: false,
  playable: true,
  why_not: null,
  new_drawings: 0,
  usd_high: 0,
  ...extra,
});

let view: Record<string, unknown>;
let calls: { url: string; method: string; body: Record<string, unknown> }[];

beforeEach(() => {
  calls = [];
  view = {
    available: true,
    mode: "2d",
    mode_automatic: "2d",
    recipe: "closeup",
    recipe_automatic: "closeup",
    recipe_manual: false,
    reason: "le personnage parle : gros plan sur son visage",
    options: [
      option("closeup", "Gros plan", { current: true, automatic: true }),
      option("entrance", "Entrée", { new_drawings: 2, usd_high: 0.27 }),
    ],
    trigger: null,
    trigger_automatic: null,
    trigger_manual: false,
    words: [
      { index: 0, text: "Il" },
      { index: 1, text: "frappe" },
    ],
    layers: [layer("decor:study", { scenes: [1, 4, 8], reused_in: [4, 8], counted_at: 1 })],
    to_check: [],
    threshold: 0.4,
    drawn: true,
    missing_drawings: 0,
    draw_usd: 0,
  };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
    calls.push({ url: String(url), method, body });
    if (method === "PUT" && String(url).endsWith("/engine2d")) {
      if (body.recipe === "entrance" && !body.confirmed) {
        return new Response(
          JSON.stringify({
            detail: "Action payante",
            plan: {
              action: "layers",
              items: [],
              scenes: [],
              usd_low: 0.13,
              usd_high: 0.27,
              notes: [],
              warnings: [],
              paid: true,
            },
          }),
          { status: 409 },
        );
      }
      view = {
        ...view,
        ...(body.trigger !== undefined ? { trigger: body.trigger, trigger_manual: body.trigger !== null } : {}),
        ...(body.recipe ? { recipe: body.recipe, recipe_manual: true } : {}),
      };
      return new Response(JSON.stringify({ view, job: null }), { status: 200 });
    }
    if (method === "PUT" || method === "POST") return new Response("{}", { status: 200 });
    return new Response(JSON.stringify(view), { status: 200 });
  }) as typeof fetch;
});

afterEach(() => cleanup());

const panel = () =>
  render(
    <ConfirmProvider>
      <Engine2DPanel
        run="r1"
        index={1}
        busy={false}
        reload={() => undefined}
        onError={() => undefined}
        onJob={() => undefined}
      />
    </ConfirmProvider>,
  );

test("the plan type is shown with its reason and the cost of the drawings it would need", async () => {
  panel();
  expect(await screen.findByText(/gros plan sur son visage/)).toBeTruthy();
  expect(screen.getByRole("option", { name: /Entrée · 2 dessins à faire/ })).toBeTruthy();
  expect(screen.queryByText("Revenir au choix automatique")).toBeNull();
});

test("a plan type that needs drawings asks for confirmation with the cost, then is applied", async () => {
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.selectOptions(screen.getByLabelText("Plan type de la scène 2"), "entrance");
  expect(await screen.findByRole("dialog")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /Confirmer|Continuer|Lancer|Oui/ }));
  await waitFor(() =>
    expect(calls.some((c) => c.method === "PUT" && c.body.confirmed === true && c.body.recipe === "entrance")).toBe(
      true,
    ),
  );
  expect(await screen.findByText("Revenir au choix automatique")).toBeTruthy();
});

test("a word of the text is clicked to become the trigger word", async () => {
  panel();
  const word = await screen.findByRole("button", { name: "frappe" });
  expect(word.getAttribute("aria-pressed")).toBe("false");
  await userEvent.click(word);
  await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.body.trigger === "frappe")).toBe(true));
  await waitFor(() => expect(screen.getByRole("button", { name: "frappe" }).getAttribute("aria-pressed")).toBe("true"));
});

test("a reused drawing says where it is used before being redrawn", async () => {
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  expect(screen.getByText(/Utilisé par les scènes 2, 5 et 9/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Redessiner decor:study" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("utilisé par les scènes 2, 5 et 9");
});

test("a mark under the threshold shows « à vérifier » and asks to click the named element", async () => {
  view = {
    ...view,
    layers: [
      layer("decor:study", {
        scenes: [1],
        marks: [
          {
            name: "slot",
            label: "la fente de l'urne",
            x: 0.5,
            y: 0.5,
            confidence: 0.2,
            source: "computed",
            trusted: false,
          },
        ],
      }),
    ],
    to_check: [["decor:study", "slot", "Cliquez sur la fente de l'urne"]],
  };
  panel();
  expect(await screen.findByText("à vérifier")).toBeTruthy();
  expect(screen.getByText("Cliquez sur la fente de l'urne")).toBeTruthy();
  const board = screen.getByTestId("marks-decor:study");
  board.getBoundingClientRect = () => ({
    left: 0,
    top: 0,
    width: 200,
    height: 100,
    right: 200,
    bottom: 100,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
  fireEvent.click(screen.getByAltText("Dessin decor:study"), { clientX: 50, clientY: 25 });
  await waitFor(() => expect(calls.some((c) => c.url.endsWith("/layers/marks") && c.method === "PUT")).toBe(true));
  const put = calls.find((c) => c.url.endsWith("/layers/marks"))!;
  expect(put.body).toMatchObject({ layer: "decor:study", name: "slot", x: 0.25, y: 0.25 });
});

test("a mark is moved with the mouse and with the arrow keys, coordinates relative to the drawing", async () => {
  const moves: [string, number, number][] = [];
  const l = layer("face:a", {
    marks: [{ name: "eye", label: "l'œil", x: 0.4, y: 0.4, confidence: 0.9, source: "computed", trusted: true }],
  });
  render(<MarkBoard layer={l as never} url="/x.png" onMove={(n, x, y) => moves.push([n, x, y])} />);
  const board = screen.getByTestId("marks-face:a");
  board.getBoundingClientRect = () => ({
    left: 10,
    top: 10,
    width: 100,
    height: 100,
    right: 110,
    bottom: 110,
    x: 10,
    y: 10,
    toJSON: () => ({}),
  });
  const dot = screen.getByRole("button", { name: "Repère l'œil" });
  fireEvent.pointerDown(dot);
  fireEvent.pointerUp(board, { clientX: 60, clientY: 35 });
  expect(moves[0]).toEqual(["eye", 0.5, 0.25]);
  fireEvent.keyDown(dot, { key: "ArrowRight" });
  expect(moves[1][0]).toBe("eye");
  expect(moves[1][1]).toBeCloseTo(0.51, 5);
  fireEvent.keyDown(dot, { key: "ArrowUp", shiftKey: true });
  expect(moves[2][2]).toBeCloseTo(0.2, 5);
  fireEvent.pointerDown(dot);
  fireEvent.pointerUp(board, { clientX: 900, clientY: -50 });
  expect(moves[3].slice(1)).toEqual([1, 0]);
});

test("a hand-placed mark is named as such", () => {
  const l = layer("face:a", {
    marks: [{ name: "eye", label: "l'œil", x: 0.4, y: 0.4, confidence: 1, source: "click", trusted: true }],
  });
  render(<MarkBoard layer={l as never} url={null} onMove={() => undefined} />);
  expect(screen.getByRole("button", { name: "Repère l'œil (à la main)" })).toBeTruthy();
});

test("a run without a staging keeps the old screen", async () => {
  view = { available: false };
  const { container } = panel();
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  expect(container.textContent).toBe("");
});

test("scene numbers are written in French", () => {
  expect(sceneList([1, 4, 8])).toBe("2, 5 et 9");
  expect(sceneList([2])).toBe("3");
});

describe("a 2D scene whose drawings are not made", () => {
  it("says so, offers to draw them with their cost, and confirms before paying", async () => {
    view = { ...view, drawn: false, missing_drawings: 3, draw_usd: 0.41, layers: [] };
    const base = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
      if (String(url).endsWith("/layers/draw")) {
        calls.push({ url: String(url), method: init?.method ?? "GET", body });
        if (!body.confirmed) {
          return new Response(
            JSON.stringify({
              detail: "Action payante",
              plan: {
                action: "layers",
                items: [],
                scenes: [],
                usd_low: 0.2,
                usd_high: 0.41,
                notes: [],
                warnings: [],
                paid: true,
              },
            }),
            { status: 409 },
          );
        }
        return new Response(JSON.stringify({ id: "j1", run: "r1", label: "Dessins", status: "running", events: [] }), {
          status: 200,
        });
      }
      return base(url, init);
    }) as typeof fetch;
    panel();
    expect(await screen.findByText(/ne sont pas dessinés/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Prévisualiser la scène 2/ })).toHaveProperty("disabled", true);
    await userEvent.click(screen.getByRole("button", { name: /Dessiner les calques \(3 dessins/ }));
    const confirm = await screen.findByRole("button", { name: /Confirmer|Continuer|Payer|Lancer/ });
    expect(calls.filter((c) => c.url.endsWith("/layers/draw"))).toHaveLength(1);
    await userEvent.click(confirm);
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/layers/draw"))).toHaveLength(2));
    const last = calls.filter((c) => c.url.endsWith("/layers/draw")).pop()!;
    expect(last.body).toEqual({ scenes: [1], confirmed: true });
  });

  it("does not offer to draw a scene in the still mode", async () => {
    view = { ...view, mode: "still", drawn: false, missing_drawings: 3 };
    panel();
    expect(await screen.findByText(/reste une image fixe/)).toBeTruthy();
    expect(screen.queryByText(/ne sont pas dessinés/)).toBeNull();
  });
});

describe("a scene whose image was dropped by hand (#218)", () => {
  it("says the image is kept, that the video animates the layers, and replaces it only after a confirmation", async () => {
    view = { ...view, still_kept: "image déposée à la main : aucune entrée dans l'index des images" };
    panel();
    expect(await screen.findByText(/Image déposée à la main : conservée/)).toBeTruthy();
    expect(screen.getByText(/animera les calques/)).toBeTruthy();
    expect(calls.filter((c) => c.url.endsWith("/use-composed"))).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Utiliser l'image composée" }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(screen.getByText(/dossier « _remplacées » de la vidéo/)).toBeTruthy();
    expect(calls.filter((c) => c.url.endsWith("/use-composed"))).toHaveLength(0);
    view = { ...view, still_kept: null };
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Utiliser l'image composée" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.url.endsWith("/engine2d/use-composed") && c.body.confirmed === true)).toBe(true),
    );
  });

  it("shows nothing when the still is the composed one", async () => {
    view = { ...view, still_kept: null };
    panel();
    await screen.findByText(/gros plan/);
    expect(screen.queryByText(/Image déposée à la main/)).toBeNull();
  });
});

const refusedView = () => {
  view = {
    ...view,
    layers: [
      layer("face:edward", {
        kind: "face",
        status: "refused",
        reasons: ["dessin coupé par le bord (droite)"],
        scenes: [1],
      }),
      layer("decor:study", { scenes: [1] }),
    ],
  };
};

test("a refused drawing is kept in one free click, without any confirmation, and the answer warns about the render", async () => {
  refusedView();
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  await userEvent.click(screen.getByRole("button", { name: "Garder ce dessin quand même" }));
  await waitFor(() => expect(calls.some((c) => c.url.endsWith("/layers/keep") && c.method === "PUT")).toBe(true));
  const keep = calls.find((c) => c.url.endsWith("/layers/keep"));
  expect(keep?.body).toEqual({ layer: "face:edward" }); // no « confirmed »: it costs nothing
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(await screen.findByText(/gardé tel quel, gratuitement/)).toBeTruthy();
  expect(screen.getByText(/un dessin refusé peut montrer un défaut/)).toBeTruthy();
});

test("a kept drawing shows the opinion of the check and offers no second keep", async () => {
  view = {
    ...view,
    layers: [
      layer("face:edward", {
        kind: "face",
        status: "kept",
        reasons: ["dessin coupé par le bord (droite)"],
        scenes: [1],
      }),
    ],
  };
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  expect(screen.getByText(/refusé par le contrôle, gardé par vous/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Garder ce dessin quand même" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Revérifier/ })).toBeNull();
});

test("rechecking the refused drawings is free and says what passes now", async () => {
  refusedView();
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url: String(url), method, body: {} });
    if (String(url).endsWith("/layers/recheck"))
      return new Response(JSON.stringify({ accepted: ["face:edward"], still_refused: {}, unreadable: {} }), {
        status: 200,
      });
    return new Response(JSON.stringify(view), { status: 200 });
  }) as typeof fetch;
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  await userEvent.click(screen.getByRole("button", { name: "Revérifier les dessins refusés (gratuit)" }));
  expect(
    await screen.findByText(/1 dessin accepté avec les règles actuelles : face:edward\. Rien n'a été payé/),
  ).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("the report of the refusals groups them by kind and code and is read only when opened", async () => {
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), method: init?.method ?? "GET", body: {} });
    if (String(url).endsWith("/layers/refusals"))
      return new Response(
        JSON.stringify({
          lines: 2,
          kinds: [
            {
              kind: "hand_held",
              drawings: 2,
              codes: [
                {
                  code: "bord",
                  french: "dessin coupé par le bord (droite)",
                  count: 2,
                  layers: ["a", "b"],
                  measures: [{ name: "contact_droite", count: 2, low: 0.2, median: 0.3, high: 0.4 }],
                },
              ],
            },
          ],
        }),
        { status: 200 },
      );
    return new Response(JSON.stringify(view), { status: 200 });
  }) as typeof fetch;
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  expect(calls.some((c) => c.url.endsWith("/layers/refusals"))).toBe(false);
  await userEvent.click(screen.getByText("Refus des contrôles dans cette vidéo"));
  expect(await screen.findByText(/hand_held \(2 dessins\)/)).toBeTruthy();
  expect(screen.getByText(/contact_droite de 0.2 à 0.4/)).toBeTruthy();
});

test("a scene stopped by a refused drawing shows it at once, with its reason, keep and redraw", async () => {
  refusedView();
  view = { ...view, drawn: false, missing_drawings: 0 };
  panel();
  const list = await screen.findByRole("list", { name: "Dessins refusés" });
  // Visible without opening the folded list of the scene's drawings.
  expect(within(list).getByRole("img", { name: "Calque refusé face:edward" })).toBeTruthy();
  expect(within(list).getByText(/dessin coupé par le bord \(droite\)/)).toBeTruthy();
  expect(within(list).queryByText(/decor:study/)).toBeNull();
  expect(screen.getByRole("button", { name: "Revérifier les dessins refusés (gratuit)" })).toBeTruthy();
  await userEvent.click(within(list).getByRole("button", { name: "Garder ce dessin quand même" }));
  await waitFor(() =>
    expect(calls.find((c) => c.url.endsWith("/layers/keep"))?.body).toEqual({ layer: "face:edward" }),
  );
  expect(within(list).getByRole("button", { name: "Redessiner face:edward" })).toBeTruthy();
});

test("the layers are read again when a task ends, without any click (#269)", async () => {
  const noop = () => undefined; // stable, like in the app
  const screenOf = (busy: boolean) => (
    <ConfirmProvider>
      <Engine2DPanel run="r1" index={1} busy={busy} reload={noop} onError={noop} onJob={noop} />
    </ConfirmProvider>
  );
  const { rerender } = render(screenOf(false));
  await screen.findByText(/gros plan/);
  const reads = () => calls.filter((c) => c.method === "GET" && c.url.endsWith("/scenes/1/engine2d")).length;
  rerender(screenOf(true)); // a drawing task starts: nothing to read yet
  await new Promise((resolve) => setTimeout(resolve, 30));
  const first = reads();
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(reads()).toBe(first);
  view = {
    ...view,
    layers: [layer("decor:study", { status: "accepted", scenes: [1] })],
  };
  rerender(screenOf(false)); // the task is over
  await waitFor(() => expect(reads()).toBe(first + 1));
  await userEvent.click(await screen.findByText(/dessins de la scène/));
  expect((await screen.findAllByText(/decor:study/)).length).toBeGreaterThan(0);
});
