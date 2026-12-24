import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConfirmProvider } from "../components/Confirm";
import { UpdateSection } from "./UpdateSection";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const view = { current: "1.8.0", latest: "1.8.0", available: false, url: "", error: null };
const reply = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

it("turns while the version is searched, then says the answer", async () => {
  let answer!: (r: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      String(url).includes("/check") ? new Promise<Response>((r) => (answer = r)) : Promise.resolve(reply(view)),
    ),
  );
  render(
    <ConfirmProvider>
      <UpdateSection />
    </ConfirmProvider>,
  );
  await screen.findByText(/Version actuelle/);
  vi.useFakeTimers();
  const button = screen.getByRole("button", { name: "Rechercher une mise à jour" });
  fireEvent.click(button);
  act(() => void vi.advanceTimersByTime(200));
  expect(button.getAttribute("aria-busy")).toBe("true");
  vi.useRealTimers();
  await act(async () => answer(reply(view)));
  expect(await screen.findByText("Vous avez la dernière version.")).toBeTruthy();
  expect(button.getAttribute("aria-busy")).toBeNull();
});
