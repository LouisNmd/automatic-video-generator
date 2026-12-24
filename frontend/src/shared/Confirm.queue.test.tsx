import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ConfirmProvider, useConfirmText } from "./Confirm";

it("answers « no » to the question that a new one replaces (#439)", async () => {
  const first = vi.fn();
  const second = vi.fn();
  function Twice() {
    const ask = useConfirmText();
    return (
      <>
        <button onClick={() => void ask("Un", "?").then(first)}>un</button>
        <button onClick={() => void ask("Deux", "?", "Oui").then(second)}>deux</button>
      </>
    );
  }
  render(
    <ConfirmProvider>
      <Twice />
    </ConfirmProvider>,
  );
  fireEvent.click(screen.getByText("un"));
  await act(async () => void fireEvent.click(screen.getByText("deux")));
  expect(first).toHaveBeenCalledWith(false);
  expect(second).not.toHaveBeenCalled();
  await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Oui" })));
  expect(second).toHaveBeenCalledWith(true);
});
