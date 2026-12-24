import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { Button } from "../ui/Button";
import { ConfirmProvider, useConfirm, withConfirmation } from "./Confirm";

afterEach(() => vi.useRealTimers());

function Paid({ send }: { send: (confirmed: boolean) => Promise<string> }) {
  const ask = useConfirm();
  return <Button onClick={() => withConfirmation(ask, "Payer", send)}>Lancer</Button>;
}

it("has no spinner while the price is shown, and turns once it is accepted (#437)", async () => {
  vi.useFakeTimers();
  const plan = { lines: [], total_usd: 0.1, nothing: false, notes: [] };
  const send = vi.fn((confirmed: boolean) =>
    confirmed
      ? new Promise<string>(() => undefined)
      : Promise.reject(new ApiError(409, "à confirmer", [], { plan })),
  );
  render(
    <ConfirmProvider>
      <Paid send={send} />
    </ConfirmProvider>,
  );
  const button = screen.getByRole("button", { name: "Lancer" });
  await act(async () => void fireEvent.click(button));
  act(() => void vi.advanceTimersByTime(1000));
  expect(screen.getByRole("dialog")).toBeTruthy();
  expect(button.getAttribute("aria-busy")).toBeNull();
  const confirm = screen.getByRole("dialog").querySelector("button.primary, button.danger") as HTMLButtonElement;
  await act(async () => void fireEvent.click(confirm));
  act(() => void vi.advanceTimersByTime(200));
  expect(send).toHaveBeenLastCalledWith(true);
  expect(button.getAttribute("aria-busy")).toBe("true");
});
