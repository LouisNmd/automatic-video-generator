import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmProvider } from "../components/Confirm";
import { NewVideoPage } from "./NewVideoPage";

const job = (extra: object = {}) => ({ id: "j1", status: "done", command: [], label: "x", events: [], ...extra });
let posted: Record<string, unknown>[];

beforeEach(() => {
  posted = [];
  window.location.hash = "";
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url);
    if (path === "/api/suggest") return new Response(JSON.stringify(job()), { status: 200 });
    if (path === "/api/jobs/j1") {
      return new Response(
        JSON.stringify(job({ result: { themes: [{ title: "Le roi", hook: "Il perd tout", angle: "à cause d'un sandwich" }] } })),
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

test("choosing a suggestion fills the topic and the angle, which stay editable, and both are sent", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "Suggérer" }));
  await userEvent.click(await screen.findByRole("button", { name: /Le roi/ }));
  const topic = screen.getByLabelText(/Choisissez un thème/) as HTMLTextAreaElement;
  const brief = screen.getByLabelText(/Angle \/ contexte/) as HTMLTextAreaElement;
  expect(topic.value).toBe("Le roi");
  expect(brief.value).toBe("Accroche proposée : Il perd tout\nAngle : à cause d'un sandwich");

  await userEvent.type(brief, "\nInsister sur la date.");
  await userEvent.click(screen.getByRole("button", { name: "Créer la vidéo" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toEqual({
    topic: "Le roi",
    brief: "Accroche proposée : Il perd tout\nAngle : à cause d'un sandwich\nInsister sur la date.",
    confirmed: false,
  });
});

test("the angle can be used with a free topic, and is empty by default", async () => {
  renderPage();
  expect((screen.getByLabelText(/Angle \/ contexte/) as HTMLTextAreaElement).value).toBe("");
  await userEvent.type(screen.getByLabelText(/Choisissez un thème/), "Un sujet libre");
  await userEvent.type(screen.getByLabelText(/Angle \/ contexte/), "Mon angle");
  await userEvent.click(screen.getByRole("button", { name: "Créer la vidéo" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ topic: "Un sujet libre", brief: "Mon angle" });
});

test("choosing another suggestion replaces both fields", async () => {
  renderPage();
  await userEvent.type(screen.getByLabelText(/Angle \/ contexte/), "ancien angle");
  await userEvent.click(screen.getByRole("button", { name: "Suggérer" }));
  await userEvent.click(await screen.findByRole("button", { name: /Le roi/ }));
  expect((screen.getByLabelText(/Angle \/ contexte/) as HTMLTextAreaElement).value).not.toContain("ancien");
});

test("the new video page says that only the script is written, then every stage is validated", () => {
  renderPage();
  expect(screen.getByText(/Seul le script est écrit/)).toBeTruthy();
});
