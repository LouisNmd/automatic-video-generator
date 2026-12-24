import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { KeysSection } from "./KeysSection";

const states = (set: boolean) => [
  { name: "GEMINI_API_KEY", label: "Gemini", purpose: "images", url: "", set },
];

test("a key is sent once, then only its status is shown", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    const set = init?.method === "PUT";
    return new Response(JSON.stringify(states(set)), { status: 200 });
  }) as typeof fetch;

  render(<KeysSection />);
  const input = await screen.findByLabelText("Nouvelle valeur pour Gemini");
  expect(input.getAttribute("type")).toBe("password");
  await userEvent.type(input, "gm-secret-123");
  await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

  await waitFor(() => expect(screen.getByText("définie")).toBeTruthy());
  expect(calls[1].url).toBe("/api/keys/GEMINI_API_KEY");
  expect(calls[1].init?.body).toBe(JSON.stringify({ value: "gm-secret-123" }));
  expect(screen.queryByDisplayValue("gm-secret-123")).toBeNull();
  expect(document.body.textContent).not.toContain("gm-secret-123");
  expect(screen.getByRole("button", { name: "Remplacer" })).toBeTruthy();
});
