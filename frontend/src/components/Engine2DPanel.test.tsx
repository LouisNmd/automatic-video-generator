import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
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
  marks: [],
  to_check: [],
  ...extra,
});

const option = (
  recipe: string,
  label: string,
  extra: Record<string, unknown> = {},
) => ({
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
    recipe: "presence",
    recipe_automatic: "presence",
    recipe_manual: false,
    reason: "le personnage parle : gros plan sur son visage",
    options: [
      option("presence", "Présence", { current: true, automatic: true }),
      option("entrance", "Entrée", { new_drawings: 2, usd_high: 0.27 }),
    ],
    trigger: null,
    trigger_automatic: null,
    trigger_manual: false,
    words: [
      { index: 0, text: "Il" },
      { index: 1, text: "frappe" },
    ],
    layers: [
      layer("decor:study", {
        scenes: [1, 4, 8],
        reused_in: [4, 8],
        counted_at: 1,
      }),
    ],
    to_check: [],
    threshold: 0.4,
    drawn: true,
    missing_drawings: 0,
    draw_usd: 0,
  };
  globalThis.fetch = vi.fn(
    async (url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body =
        typeof init?.body === "string"
          ? (JSON.parse(init.body) as Record<string, unknown>)
          : {};
      calls.push({ url: String(url), method, body });
      if (method === "PUT" && String(url).endsWith("/engine2d")) {
        view = {
          ...view,
          ...(body.trigger !== undefined
            ? { trigger: body.trigger, trigger_manual: body.trigger !== null }
            : {}),
          ...(body.recipe ? { recipe: body.recipe, recipe_manual: true } : {}),
        };
        return new Response(JSON.stringify({ view, job: null }), {
          status: 200,
        });
      }
      if (method === "PUT" || method === "POST")
        return new Response("{}", { status: 200 });
      return new Response(JSON.stringify(view), { status: 200 });
    },
  ) as typeof fetch;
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
  expect(
    screen.getByRole("option", { name: /Entrée · 2 dessins à faire/ }),
  ).toBeTruthy();
  expect(screen.queryByText("Revenir au choix automatique")).toBeNull();
});

test("changing the plan type only saves the choice: free, no confirmation, no drawing, and the cost is shown", async () => {
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.selectOptions(
    screen.getByLabelText("Plan type de la scène 2"),
    "entrance",
  );
  await waitFor(() =>
    expect(
      calls.some((c) => c.method === "PUT" && c.body.recipe === "entrance"),
    ).toBe(true),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls.some((c) => c.url.endsWith("/layers/draw"))).toBe(false);
  expect(
    calls.find((c) => c.method === "PUT" && c.body.recipe === "entrance")?.body
      .confirmed,
  ).toBeFalsy();
  expect(await screen.findByText("Revenir au choix automatique")).toBeTruthy();
  expect(screen.getByText(/dessinera 2 dessins \(≈/)).toBeTruthy();
});

test("a word of the text is clicked to become the trigger word", async () => {
  panel();
  const word = await screen.findByRole("button", { name: "frappe" });
  expect(word.getAttribute("aria-pressed")).toBe("false");
  await userEvent.click(word);
  await waitFor(() =>
    expect(
      calls.some((c) => c.method === "PUT" && c.body.trigger === "frappe"),
    ).toBe(true),
  );
  await waitFor(() =>
    expect(
      screen
        .getByRole("button", { name: "frappe" })
        .getAttribute("aria-pressed"),
    ).toBe("true"),
  );
});

test("a reused drawing says where it is used before being redrawn", async () => {
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  expect(screen.getByText(/Utilisé par les scènes 2, 5 et 9/)).toBeTruthy();
  await userEvent.click(
    screen.getByRole("button", { name: "Redessiner l'image" }),
  );
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("utilisé par les scènes 2, 5 et 9");
});

test("one launch button and one redraw button per scene, no duplicate", async () => {
  panel();
  await screen.findByText(/gros plan/);
  expect(
    screen.getAllByRole("button", {
      name: /Lancer l'animation 2D|lancer l'animation/,
    }),
  ).toHaveLength(1);
  expect(
    screen.getAllByRole("button", { name: "Redessiner l'image" }),
  ).toHaveLength(1);
  expect(
    screen.queryByRole("button", { name: /Prévisualiser la scène/ }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: /Dessiner les calques \(/ }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: /^Redessiner (decor|face)/ }),
  ).toBeNull();
});

test("the free actions are in one « Plus d'actions » menu, and « Escape » closes it", async () => {
  view = {
    ...view,
    recipe_manual: true,
    still_kept: "image déposée à la main",
  };
  panel();
  await screen.findByText(/gros plan/);
  const summary = screen.getByText("Plus d'actions");
  expect(summary.getAttribute("aria-expanded")).toBe("false");
  const menu = summary.closest("details") as HTMLDetailsElement;
  for (const name of [
    "Vérifier les repères",
    "Revenir au choix automatique",
    "Utiliser l'image composée",
  ]) {
    expect(within(menu).getByRole("button", { name })).toBeTruthy();
  }
  fireEvent.click(summary);
  await waitFor(() =>
    expect(summary.getAttribute("aria-expanded")).toBe("true"),
  );
  fireEvent.keyDown(menu, { key: "Escape" });
  await waitFor(() =>
    expect(summary.getAttribute("aria-expanded")).toBe("false"),
  );
});

test("the launch label follows the state: to draw, to launch, to launch again", async () => {
  view = { ...view, missing_drawings: 2, draw_usd: 0.13, drawn: false };
  const first = panel();
  expect(
    await screen.findByRole("button", {
      name: /Dessiner les calques et lancer l'animation \(≈/,
    }),
  ).toBeTruthy();
  first.unmount();
  view = { ...view, missing_drawings: 0, drawn: true, preview_made: false };
  const second = panel();
  expect(
    await screen.findByRole("button", { name: "Lancer l'animation 2D" }),
  ).toBeTruthy();
  second.unmount();
  view = { ...view, preview_made: true };
  panel();
  expect(
    await screen.findByRole("button", { name: "Relancer l'animation 2D" }),
  ).toBeTruthy();
});

test("nothing to draw: launching sends one request with then_preview and asks no confirmation", async () => {
  panel();
  await userEvent.click(
    await screen.findByRole("button", { name: /Lancer l'animation 2D/ }),
  );
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/layers/draw"))).toBe(true),
  );
  expect(calls.find((c) => c.url.endsWith("/layers/draw"))?.body).toEqual({
    scenes: [1],
    then_preview: true,
    confirmed: false,
  });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a drawing being made shows the old image dimmed with a text, never an empty area", async () => {
  render(
    <ConfirmProvider>
      <Engine2DPanel
        run="r1"
        index={1}
        busy={true}
        reload={() => undefined}
        onError={() => undefined}
        onJob={() => undefined}
        layerStatus={{ "decor:study": "started" }}
        taskText="Dessin des calques… 1 sur 2"
      />
    </ConfirmProvider>,
  );
  await screen.findByText(/gros plan/);
  const old = (
    await screen.findAllByAltText("Calque decor:study (en cours de dessin)")
  )[0];
  expect(old.className).toContain("dimmed");
  expect(screen.getAllByText("Dessin en cours…").length).toBeGreaterThan(0);
  expect(
    screen.getByRole("button", { name: "Dessin des calques… 1 sur 2" }),
  ).toHaveProperty("disabled", true);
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
  fireEvent.click(screen.getByAltText("Dessin decor:study"), {
    clientX: 50,
    clientY: 25,
  });
  await waitFor(() =>
    expect(
      calls.some((c) => c.url.endsWith("/layers/marks") && c.method === "PUT"),
    ).toBe(true),
  );
  const put = calls.find((c) => c.url.endsWith("/layers/marks"))!;
  expect(put.body).toMatchObject({
    layer: "decor:study",
    name: "slot",
    x: 0.25,
    y: 0.25,
  });
});

test("a mark is moved with the mouse and with the arrow keys, coordinates relative to the drawing", async () => {
  const moves: [string, number, number][] = [];
  const l = layer("face:a", {
    marks: [
      {
        name: "eye",
        label: "l'œil",
        x: 0.4,
        y: 0.4,
        confidence: 0.9,
        source: "computed",
        trusted: true,
      },
    ],
  });
  render(
    <MarkBoard
      layer={l as never}
      url="/x.png"
      onMove={(n, x, y) => moves.push([n, x, y])}
    />,
  );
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
    marks: [
      {
        name: "eye",
        label: "l'œil",
        x: 0.4,
        y: 0.4,
        confidence: 1,
        source: "click",
        trusted: true,
      },
    ],
  });
  render(<MarkBoard layer={l as never} url={null} onMove={() => undefined} />);
  expect(
    screen.getByRole("button", { name: "Repère l'œil (à la main)" }),
  ).toBeTruthy();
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
    view = {
      ...view,
      drawn: false,
      missing_drawings: 3,
      draw_usd: 0.41,
      layers: [],
    };
    const base = globalThis.fetch;
    globalThis.fetch = vi.fn(
      async (url: RequestInfo | URL, init?: RequestInit) => {
        const body =
          typeof init?.body === "string"
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : {};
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
          return new Response(
            JSON.stringify({
              id: "j1",
              run: "r1",
              label: "Dessins",
              status: "running",
              events: [],
            }),
            {
              status: 200,
            },
          );
        }
        return base(url, init);
      },
    ) as typeof fetch;
    panel();
    expect(await screen.findByText(/ne sont pas dessinés/)).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /Prévisualiser la scène/ }),
    ).toBeNull();
    await userEvent.click(
      screen.getByRole("button", {
        name: /Dessiner les calques et lancer l'animation \(≈/,
      }),
    );
    const confirm = await screen.findByRole("button", {
      name: /Confirmer|Continuer|Payer|Lancer/,
    });
    expect(calls.filter((c) => c.url.endsWith("/layers/draw"))).toHaveLength(1);
    await userEvent.click(confirm);
    await waitFor(() =>
      expect(calls.filter((c) => c.url.endsWith("/layers/draw"))).toHaveLength(
        2,
      ),
    );
    const last = calls.filter((c) => c.url.endsWith("/layers/draw")).pop()!;
    expect(last.body).toEqual({
      scenes: [1],
      then_preview: true,
      confirmed: true,
    });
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
    view = {
      ...view,
      still_kept:
        "image déposée à la main : aucune entrée dans l'index des images",
    };
    panel();
    expect(
      await screen.findByText(/Image déposée à la main : conservée/),
    ).toBeTruthy();
    expect(screen.getByText(/animera les calques/)).toBeTruthy();
    expect(calls.filter((c) => c.url.endsWith("/use-composed"))).toHaveLength(
      0,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Utiliser l'image composée" }),
    );
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(
      screen.getByText(/dossier « _remplacées » de la vidéo/),
    ).toBeTruthy();
    expect(calls.filter((c) => c.url.endsWith("/use-composed"))).toHaveLength(
      0,
    );
    view = { ...view, still_kept: null };
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Utiliser l'image composée",
      }),
    );
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.url.endsWith("/engine2d/use-composed") &&
            c.body.confirmed === true,
        ),
      ).toBe(true),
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
  await userEvent.click(
    screen.getByRole("button", { name: "Garder ce dessin quand même" }),
  );
  await waitFor(() =>
    expect(
      calls.some((c) => c.url.endsWith("/layers/keep") && c.method === "PUT"),
    ).toBe(true),
  );
  const keep = calls.find((c) => c.url.endsWith("/layers/keep"));
  expect(keep?.body).toEqual({ layer: "face:edward" }); // no « confirmed »: it costs nothing
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(await screen.findByText(/gardé tel quel, gratuitement/)).toBeTruthy();
  expect(
    screen.getByText(/un dessin refusé peut montrer un défaut/),
  ).toBeTruthy();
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
  expect(
    screen.getByText(/refusé par le contrôle, gardé par vous/),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Garder ce dessin quand même" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: /Revérifier/ })).toBeNull();
});

test("rechecking the refused drawings is free and says what passes now", async () => {
  refusedView();
  globalThis.fetch = vi.fn(
    async (url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url: String(url), method, body: {} });
      if (String(url).endsWith("/layers/recheck"))
        return new Response(
          JSON.stringify({
            accepted: ["face:edward"],
            still_refused: {},
            unreadable: {},
          }),
          {
            status: 200,
          },
        );
      return new Response(JSON.stringify(view), { status: 200 });
    },
  ) as typeof fetch;
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  await userEvent.click(
    screen.getByRole("button", {
      name: "Revérifier les dessins refusés (gratuit)",
    }),
  );
  expect(
    await screen.findByText(
      /1 dessin accepté avec les règles actuelles : face:edward\. Rien n'a été payé/,
    ),
  ).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("the report of the refusals groups them by kind and code and is read only when opened", async () => {
  globalThis.fetch = vi.fn(
    async (url: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(url), method: init?.method ?? "GET", body: {} });
      if (String(url).endsWith("/layers/refusals"))
        return new Response(
          JSON.stringify({
            lines: 2,
            kinds: [
              {
                kind: "standing",
                drawings: 2,
                codes: [
                  {
                    code: "bord",
                    french: "dessin coupé par le bord (droite)",
                    count: 2,
                    layers: ["a", "b"],
                    measures: [
                      {
                        name: "contact_droite",
                        count: 2,
                        low: 0.2,
                        median: 0.3,
                        high: 0.4,
                      },
                    ],
                  },
                ],
              },
            ],
          }),
          { status: 200 },
        );
      return new Response(JSON.stringify(view), { status: 200 });
    },
  ) as typeof fetch;
  panel();
  await screen.findByText(/gros plan/);
  await userEvent.click(screen.getByText(/dessins de la scène/));
  expect(calls.some((c) => c.url.endsWith("/layers/refusals"))).toBe(false);
  await userEvent.click(
    screen.getByText("Refus des contrôles dans cette vidéo"),
  );
  expect(await screen.findByText(/standing \(2 dessins\)/)).toBeTruthy();
  expect(screen.getByText(/contact_droite de 0.2 à 0.4/)).toBeTruthy();
});

test("a refused drawing is visible at once with its reason, preselected for « Redessiner l'image », and can be kept", async () => {
  refusedView();
  view = { ...view, drawn: false, missing_drawings: 0 };
  panel();
  const group = await screen.findByRole("group", {
    name: "Dessin à redessiner",
  });
  expect(
    within(group).getByText(/dessin coupé par le bord \(droite\)/),
  ).toBeTruthy();
  expect(
    (
      within(group).getByRole("radio", {
        name: /face:edward/,
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  await userEvent.click(
    within(group).getByRole("button", { name: "Garder ce dessin quand même" }),
  );
  await waitFor(() =>
    expect(calls.find((c) => c.url.endsWith("/layers/keep"))?.body).toEqual({
      layer: "face:edward",
    }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Redessiner l'image" }),
  );
  await waitFor(() =>
    expect(
      calls.find((c) => c.url.endsWith("/layers/redraw"))?.body,
    ).toMatchObject({ layers: ["face:edward"] }),
  );
});

test("the layers are read again when a task ends, without any click (#269)", async () => {
  const noop = () => undefined; // stable, like in the app
  const screenOf = (busy: boolean) => (
    <ConfirmProvider>
      <Engine2DPanel
        run="r1"
        index={1}
        busy={busy}
        reload={noop}
        onError={noop}
        onJob={noop}
      />
    </ConfirmProvider>
  );
  const { rerender } = render(screenOf(false));
  await screen.findByText(/gros plan/);
  const reads = () =>
    calls.filter(
      (c) => c.method === "GET" && c.url.endsWith("/scenes/1/engine2d"),
    ).length;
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

test("a click on a whole picture places a protected zone, resized and removed from the same place (#290)", async () => {
  const zone = {
    name: "person_1",
    label: "le personnage 1",
    x: 0.4,
    y: 0.6,
    confidence: 1,
    source: "click",
  };
  view = {
    ...view,
    recipe: "living_scene",
    layers: [
      layer("scene:1", {
        kind: "scene",
        scenes: [1],
        file: "visuals/layers/scene_1.png",
        marks: [{ ...zone, trusted: true, radius: 0.15 }],
      }),
    ],
  };
  panel();
  const board = await screen.findByTestId("marks-scene:1");
  expect(screen.getByTestId("zone-person_1").style.height).toBe("30%");
  fireEvent.click(board);
  await waitFor(() =>
    expect(
      calls.some((c) => c.method === "PUT" && c.body.name === "person_2"),
    ).toBe(true),
  );
  const size = screen.getByLabelText(/Taille de la zone : le personnage 1/);
  fireEvent.change(size, { target: { value: "0.3" } });
  fireEvent.keyUp(size, { key: "ArrowRight" });
  await waitFor(() =>
    expect(
      calls.some((c) => c.body.name === "person_1" && c.body.radius === 0.3),
    ).toBe(true),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Retirer les zones protégées" }),
  );
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/marks/recalculate"))).toBe(true),
  );
});

test("an object scene left as a still image offers every plan, and picking one only saves it (#289)", async () => {
  view = {
    ...view,
    mode: "still",
    recipe: null,
    recipe_automatic: null,
    options: [
      option("living_set", "Décor vivant"),
      option("presence", "Présence", {
        why_not: "Cette scène n'a pas de personnage pour ce plan",
      }),
    ],
    layers: [],
  };
  panel();
  const select = await screen.findByLabelText("Plan type de la scène 2");
  expect(
    screen.getByRole("option", {
      name: /Présence · Cette scène n'a pas de personnage/,
    }),
  ).toBeTruthy();
  await userEvent.selectOptions(select, "living_set");
  await waitFor(() =>
    expect(
      calls.some((c) => c.method === "PUT" && c.body.recipe === "living_set"),
    ).toBe(true),
  );
});

test("every mark has a number and a line of legend saying its state in words (#270)", () => {
  const mark = (name: string, label: string, extra: Record<string, unknown>) => ({
    name,
    label,
    x: 0.4,
    y: 0.4,
    confidence: 0.9,
    source: "computed",
    trusted: true,
    ...extra,
  });
  const l = layer("face:a", {
    marks: [
      mark("ground", "le sol", {}),
      mark("neck", "le cou", { x: 0.42, confidence: 0.4, trusted: false }),
      mark("head", "la tête", { y: 0.9, source: "click" }),
    ],
  });
  render(<MarkBoard layer={l as never} url={null} onMove={() => undefined} />);
  const lines = screen.getAllByRole("listitem").map((item) => item.textContent);
  expect(lines).toEqual([
    "le sol : sûr",
    "le cou : peu fiable (confiance 40 %) : à vérifier",
    "la tête : placé à la main",
  ]);
  expect(screen.getByRole("button", { name: "Repère le sol" }).textContent).toBe("1");
  // Two points close together do not put their numbers on the same side.
  expect(screen.getByRole("button", { name: "Repère le cou" }).firstElementChild?.className).toContain("mark-left");
  expect(screen.getByRole("button", { name: "Repère la tête (à la main)" }).className).toContain("mark-hand");
});

test("the size of the character is chosen with its share of the height, and the sizes are compared", async () => {
  Object.assign(view, { size: "normal", size_percent: 60 });
  panel();
  expect(await screen.findByText(/fait 60 % de la hauteur/)).toBeTruthy();
  fireEvent.click(screen.getByLabelText("Grand"));
  await waitFor(() =>
    expect(
      vi.mocked(fetch).mock.calls.some(([, init]) => init?.method === "PUT" && String(init.body).includes('"size":"large"')),
    ).toBe(true),
  );
  expect(screen.getByRole("button", { name: "Comparer les tailles" })).toBeTruthy();
});
