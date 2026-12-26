import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SceneView } from "../../api/client";
import type { DiagramView } from "../../api/diagram";
import { typed } from "../../shared/drafts";
import { DiagramBlock } from "./DiagramBlock";

const NODE = { value: "none", label: "Rien" };
const field = (name: string, label: string, kind: string, more: object = {}) => ({
  name, label, kind, required: true, upper: true, choices: [], columns: [], min_rows: 0, max_rows: 0, ...more,
});
const figure = (id: string, label: string, fields: object[], more: object = {}) => ({
  figure: id, label, purpose: `but de ${label}`, fields, triggers: 1, triggers_by_direction: {}, ...more,
});
const SHEET = {
  figure: "magnifier", link: "", triggers: ["prisme"], text: "LE PRISME", date: "", focus: "prisme", title: "",
  belief: "", verdict: "", kind: "", left: { kind: "none", name: "" }, right: { kind: "none", name: "" }, pairs: [],
  points: [], between: "", value: 0, before: "", unit: "", bars: [], together: false, direction: "", source: "",
  items: [],
};
const scene = (index: number, more: object = {}) => ({
  index, sentence: "Newton prend un prisme.", words: ["Newton", "prend", "un", "prisme."], sheet: SHEET, by: "claude",
  revertible: false, problems: [], outdated: [], objects: [{ name: "prisme", box: [100, 100, 500, 500], by: "claude" }],
  previous: [], beliefs: [], ...more,
});
const view = (more: object = {}) =>
  ({
    active: true, state: "ready", max_chars: 26, max_words: 5, cast: [], links: [{ value: "", label: "aucun mot" }],
    figures: [
      figure("magnifier", "Loupe", [field("focus", "Objet", "object"), field("text", "Étiquette", "text")]),
      figure("equation", "Égal ou différent", [
        field("pairs", "Comparaisons", "rows", {
          min_rows: 1,
          max_rows: 2,
          columns: [{ name: "left", label: "Gauche", kind: "text", upper: true, choices: [NODE] }],
        }),
      ], { triggers: 2 }),
    ],
    scenes: [scene(0, more), scene(1)],
  }) as unknown as DiagramView;

const saved: { url: string; body: unknown }[] = [];

function show(more: object = {}) {
  const data = view(more);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      saved.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
      return new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
    }),
  );
  function Harness({ index }: { index: number }) {
    const [host, setHost] = useState<HTMLDivElement | null>(null);
    const preview = useRef<(() => Promise<boolean>) | null>(null);
    return (
      <>
        <div ref={setHost} />
        <DiagramBlock
          key={index}
          run="r"
          scene={{ index, image: { path: "a.png", version: "1" } } as unknown as SceneView}
          view={data}
          busy={false}
          onView={() => {}}
          reload={() => {}}
          onError={() => {}}
          host={host}
          onBoxing={() => {}}
          beforePreviewRef={preview}
        />
      </>
    );
  }
  const result = render(<Harness index={0} />);
  return { open: (index: number) => result.rerender(<Harness index={index} />) };
}

const figureSelect = () => screen.getByRole("combobox", { name: "Figure" });

afterEach(() => {
  typed.clear();
  saved.length = 0;
  vi.unstubAllGlobals();
});

describe("DiagramBlock", () => {
  it("shows the fields of the figure chosen and keeps the common ones", () => {
    show();
    expect(screen.getByText("proposé par Claude")).toBeTruthy();
    expect(screen.getByText("9/26")).toBeTruthy();
    fireEvent.change(figureSelect(), { target: { value: "equation" } });
    expect(screen.queryByRole("textbox", { name: "Étiquette" })).toBeNull();
    expect(screen.getByRole("textbox", { name: "Comparaisons 1 : gauche" })).toBeTruthy();
    expect(screen.getByText("Apparaît sur (deux mots)")).toBeTruthy();
    fireEvent.change(figureSelect(), { target: { value: "magnifier" } });
    expect((screen.getByRole("textbox", { name: "Étiquette" }) as HTMLInputElement).value).toBe("LE PRISME");
  });

  it("chooses the word by clicking it, writes in capitals and saves", async () => {
    show();
    const word = screen.getByRole("button", { name: "Newton" });
    fireEvent.click(word);
    expect(word.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "prisme." }).getAttribute("aria-pressed")).toBe("false");
    fireEvent.change(screen.getByRole("textbox", { name: "Étiquette" }), { target: { value: "un verre" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer le schéma" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0].url).toContain("/diagram/0");
    expect(saved[0].body).toMatchObject({ text: "UN VERRE", triggers: ["Newton"] });
  });

  it("draws a new box with two clicks", async () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Ajouter un objet" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Nom du nouvel objet" }), { target: { value: "Volet" } });
    fireEvent.click(screen.getByRole("button", { name: "Placer son cadre" }));
    const picture = screen.getByTestId("object-picture");
    picture.getBoundingClientRect = () => ({ left: 100, top: 50, width: 200, height: 400 }) as DOMRect;
    fireEvent.click(picture, { clientX: 140, clientY: 90 });
    expect(screen.getByText("Cliquez le coin en bas à droite de « volet ».")).toBeTruthy();
    fireEvent.click(picture, { clientX: 200, clientY: 250 });
    await waitFor(() => expect(saved).toHaveLength(1));
    const body = saved[0].body as { objects: unknown[] };
    expect(body.objects).toContainEqual({ name: "volet", box: [200, 100, 500, 500], by: "hand" });
  });

  it("says the problems in words", () => {
    show({ problems: ["objet « licorne » introuvable dans l'image"] });
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("sera montrée sans schéma tant que");
    expect(within(alert).getByRole("listitem").textContent).toContain("licorne");
  });

  it("keeps what is typed when another scene is opened", () => {
    const { open } = show();
    fireEvent.change(screen.getByRole("textbox", { name: "Étiquette" }), { target: { value: "gardé" } });
    open(1);
    expect((screen.getByRole("textbox", { name: "Étiquette" }) as HTMLInputElement).value).toBe("LE PRISME");
    open(0);
    expect((screen.getByRole("textbox", { name: "Étiquette" }) as HTMLInputElement).value).toBe("GARDÉ");
  });
});
