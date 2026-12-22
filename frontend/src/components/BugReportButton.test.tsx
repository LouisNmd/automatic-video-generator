import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BugReportButton } from "./BugReportButton";

afterEach(cleanup);

test("the report is shown, rewritten with the note, copied through the app, and Escape gives the focus back", async () => {
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
    sent.push({ path: String(url), body });
    if (String(url) === "/api/clipboard") return new Response(JSON.stringify({ done: true, detail: "" }));
    return new Response(JSON.stringify({ title: "t", text: `# Rapport ${String(body.note)}`, omitted: [], size: 10 }));
  }) as typeof fetch;
  render(<BugReportButton run="r1" scene={2} />);
  const opener = screen.getByRole("button", { name: "Signaler un bug" });
  await userEvent.click(opener);
  expect(await screen.findByDisplayValue("# Rapport")).toBeTruthy();
  expect(sent[0]).toEqual({ path: "/api/runs/r1/bug-report", body: { note: "", scene: 2 } });
  await userEvent.type(screen.getByLabelText("Ce que vous avez observé (facultatif)"), "Vu");
  expect(await screen.findByDisplayValue("# Rapport Vu", {}, { timeout: 2000 })).toBeTruthy();
  expect(sent.filter((s) => s.path.endsWith("bug-report"))).toHaveLength(2);
  await userEvent.click(screen.getByRole("button", { name: "Copier" }));
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Copié"));
  expect(sent.at(-1)).toEqual({ path: "/api/clipboard", body: { text: "# Rapport Vu" } });
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
});
