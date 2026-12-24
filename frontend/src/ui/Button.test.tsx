import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Button } from "./Button";
import { WaitingOnPerson } from "./pending";

afterEach(() => vi.useRealTimers());

const deferred = () => {
  let resolve!: () => void;
  let reject!: (e: Error) => void;
  const promise = new Promise<void>((a, b) => {
    resolve = a;
    reject = b;
  });
  return { promise, resolve, reject };
};

it("shows the spinner after 200 ms, ignores a second click and keeps the focus", async () => {
  vi.useFakeTimers();
  const answer = deferred();
  const click = vi.fn(() => answer.promise);
  render(<Button onClick={click}>Aller</Button>);
  const button = screen.getByRole("button");
  button.focus();
  fireEvent.click(button);
  fireEvent.click(button);
  expect(click).toHaveBeenCalledTimes(1);
  expect(button.className).not.toContain("busy");
  act(() => void vi.advanceTimersByTime(200));
  expect(button.getAttribute("aria-busy")).toBe("true");
  expect(document.activeElement).toBe(button);
  await act(async () => answer.resolve());
  expect(button.getAttribute("aria-busy")).toBeNull();
  fireEvent.click(button);
  expect(click).toHaveBeenCalledTimes(2);
});

it("stops on a failure that the caller handles, and survives being removed", async () => {
  vi.useFakeTimers();
  const answer = deferred();
  const failed = vi.fn();
  const { unmount } = render(<Button onClick={() => answer.promise.catch(failed)}>Aller</Button>);
  fireEvent.click(screen.getByRole("button"));
  unmount();
  await act(async () => answer.reject(new Error("coupé")));
  expect(failed).toHaveBeenCalled();
});

it("has no spinner while a confirmation waits for the person", () => {
  vi.useFakeTimers();
  render(
    <WaitingOnPerson.Provider value>
      <Button onClick={() => new Promise(() => undefined)}>Payer</Button>
    </WaitingOnPerson.Provider>,
  );
  fireEvent.click(screen.getByRole("button"));
  act(() => void vi.advanceTimersByTime(1000));
  expect(screen.getByRole("button").getAttribute("aria-busy")).toBeNull();
});

it("turns again when the page is reopened during the long task that the button started", () => {
  vi.useFakeTimers();
  const click = vi.fn();
  render(
    <Button busy onClick={click}>
      Refaire la voix
    </Button>,
  );
  act(() => void vi.advanceTimersByTime(200));
  const button = screen.getByRole("button");
  expect(button.getAttribute("aria-busy")).toBe("true");
  fireEvent.click(button);
  expect(click).not.toHaveBeenCalled();
});
