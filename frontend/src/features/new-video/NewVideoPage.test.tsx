import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "../../shared/Confirm";
import { NewVideoPage } from "./NewVideoPage";

const job = (extra: object = {}) => ({ id: "j1", status: "done", command: [], label: "x", events: [], ...extra });
let posted: Record<string, unknown>[];
let themes: object[];

beforeEach(() => {
  posted = [];
  themes = [
    {
      title: "Le roi vaincu",
      subject: "Un roi perd une bataille à cause d'un sandwich.",
      angle: "Suivre le sandwich.",
      context: "Au Moyen Âge.",
      emotion: "surprise",
    },
  ];
  window.location.hash = "";
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    if (path === "/api/themes") return new Response("null", { status: 200 });
    if (path === "/api/suggest") return new Response(JSON.stringify(job()), { status: 200 });
    if (path === "/api/jobs/j1") {
      return new Response(
        JSON.stringify(job({ result: { themes, requested: 8, reviewed: true, date: "" } })),
        { status: 200 },
      );
    }
    if (path === "/api/runs" && init?.method === "POST") {
      posted.push(JSON.parse(String(init.body)) as Record<string, unknown>);
      return new Response(JSON.stringify(job({ id: "j2", status: "running", run: null })), { status: 200 });
    }
    return new Response(JSON.stringify(job({ id: "j2", status: "running", run: null })), { status: 200 });
  }) as typeof fetch;
});

afterEach(() => cleanup());

function renderPage() {
  render(
    <ConfirmProvider>
      <NewVideoPage />
    </ConfirmProvider>,
  );
}

const field = (name: string) => screen.getByRole("textbox", { name }) as HTMLTextAreaElement;

async function pick() {
  await userEvent.click(screen.getByRole("button", { name: "Suggérer" }));
  await userEvent.click(await screen.findByRole("button", { name: "Choisir ce thème" }));
}

test("a theme fills the four fields, which stay editable, and no duration is sent", async () => {
  renderPage();
  await pick();
  expect(field("Sujet").value).toBe("Un roi perd une bataille à cause d'un sandwich.");
  expect(field("Angle").value).toBe("Suivre le sandwich.");
  expect(field("Contexte").value).toBe("Au Moyen Âge.");
  await userEvent.type(field("Angle"), " Insister.");
  await userEvent.click(screen.getByRole("button", { name: "Créer la vidéo" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toEqual({
    topic: "Un roi perd une bataille à cause d'un sandwich.",
    angle: "Suivre le sandwich. Insister.",
    context: "Au Moyen Âge.",
    emotion: "surprise",
    title: "Le roi vaincu",
    confirmed: false,
  });
});

test("a free subject is sent without a working name", async () => {
  renderPage();
  await userEvent.type(field("Sujet"), "Un sujet libre");
  await userEvent.click(screen.getByRole("button", { name: "Créer la vidéo" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ topic: "Un sujet libre", angle: "", title: "" });
});

test("what was typed by hand is only replaced on a yes", async () => {
  renderPage();
  await userEvent.type(field("Angle"), "mon angle");
  await pick();
  await userEvent.click(screen.getByRole("button", { name: "Annuler" }));
  expect(field("Angle").value).toBe("mon angle");
  await userEvent.click(screen.getByRole("button", { name: "Choisir ce thème" }));
  await userEvent.click(screen.getByRole("button", { name: "Remplacer" }));
  expect(field("Angle").value).toBe("Suivre le sandwich.");
});

test("the new video page says that only the script is written, then every stage is validated", () => {
  renderPage();
  expect(screen.getByText(/Seul le script est écrit/)).toBeTruthy();
});

test("« Tout faire d'une traite » asks for the whole chain; « Créer la vidéo » is unchanged", async () => {
  renderPage();
  await pick();
  await userEvent.click(screen.getByRole("button", { name: "Tout faire d'une traite" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].all_in_one).toBe(true);
  cleanup();
  renderPage();
  await pick();
  await userEvent.click(screen.getByRole("button", { name: "Créer la vidéo" }));
  await waitFor(() => expect(posted).toHaveLength(2));
  expect("all_in_one" in posted[1]).toBe(false);
});
