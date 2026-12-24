import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { KeychainNotice } from "./KeychainNotice";

afterEach(cleanup);

const answer = (state: object) =>
  (globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(state))) as unknown as typeof fetch);

describe("Message avant la demande du trousseau (#419)", () => {
  it("asks nothing before « Continuer », then opens the app", async () => {
    answer({ notice: false, old_entries: 0, error: null });
    const done = vi.fn();
    render(<KeychainNotice state={{ notice: true, old_entries: 0, error: null }} onDone={done} />);
    expect(screen.getByText(/une fois pour cette version/)).toBeTruthy();
    expect(globalThis.fetch).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Continuer" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
  });

  it("announces one question for each old key, and offers to try again after a refusal", async () => {
    answer({ notice: false, old_entries: 0, error: "Trousseau inaccessible" });
    const done = vi.fn();
    render(<KeychainNotice state={{ notice: true, old_entries: 7, error: null }} onDone={done} />);
    expect(screen.getByText(/une fois par ancienne clé/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Continuer" }));
    expect(await screen.findByRole("button", { name: "Réessayer" })).toBeTruthy();
    expect(done).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Ouvrir sans les clés" }));
    expect(done).toHaveBeenCalled();
  });
});
