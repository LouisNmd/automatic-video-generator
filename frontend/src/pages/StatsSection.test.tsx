import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StatsSection } from "./StatsSection";

let connections: { youtube: { state: string; note: string }; instagram: { state: string; note: string } };
let calls: { url: string; method: string; body: unknown }[];

beforeEach(() => {
  calls = [];
  connections = { youtube: { state: "unset", note: "" }, instagram: { state: "unset", note: "" } };
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    calls.push({ url: String(url), method, body });
    if (method === "PUT" && String(url).endsWith("/youtube/client")) connections.youtube.state = "ready";
    return new Response(JSON.stringify(connections), { status: 200 });
  }) as typeof fetch;
});
afterEach(() => cleanup());

test("the client file is sent once and never shown again", async () => {
  render(<StatsSection />);
  const box = await screen.findByLabelText("Fichier client Google");
  await userEvent.type(box, "x");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer le fichier client" }));
  await waitFor(() => expect(screen.getByRole("button", { name: /Connecter YouTube/ })).toBeTruthy());
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ content: "x" });
  expect(screen.queryByLabelText("Fichier client Google")).toBeNull();
});

test("Instagram says it needs a professional account and takes a token", async () => {
  render(<StatsSection />);
  expect(await screen.findByText(/compte professionnel/)).toBeTruthy();
  await userEvent.type(screen.getByLabelText("Jeton d'accès Instagram"), "tok");
  await userEvent.click(screen.getByRole("button", { name: "Connecter Instagram" }));
  await waitFor(() => expect(calls.some((c) => c.url.endsWith("/instagram/token"))).toBe(true));
});
