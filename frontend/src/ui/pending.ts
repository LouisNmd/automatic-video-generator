import { createContext, useContext, useEffect, useRef, useState, type MouseEvent } from "react";

/**
 * True while the app waits for the person (a confirmation, unsaved changes): no spinner then, the network is not what
 * is awaited (#437).
 */
export const WaitingOnPerson = createContext(false);

/** How long an answer may take before the spinner shows, so that an immediate one does not flicker. */
export const SPINNER_DELAY_MS = 200;

const isPromise = (value: unknown): value is Promise<unknown> =>
  typeof (value as Promise<unknown> | undefined)?.then === "function";

/**
 * What a button needs to show that its click waits for an answer: a second click is ignored from the first instant,
 * the spinner comes after `SPINNER_DELAY_MS`. A rejected promise stays the caller's to handle.
 */
export function useWaiting(onClick: ((e: MouseEvent<HTMLButtonElement>) => void) | undefined, busy: boolean) {
  const [pending, setPending] = useState(false);
  const [shown, setShown] = useState(false);
  const running = useRef(false);
  const asking = useContext(WaitingOnPerson);
  const active = busy || pending;

  useEffect(() => {
    if (!active || asking) return;
    const timer = window.setTimeout(() => setShown(true), SPINNER_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
      setShown(false);
    };
  }, [active, asking]);

  const click = (e: MouseEvent<HTMLButtonElement>) => {
    if (running.current || busy) {
      e.preventDefault();
      return;
    }
    const result: unknown = onClick?.(e);
    if (!isPromise(result)) return;
    running.current = true;
    setPending(true);
    const done = () => {
      running.current = false;
      setPending(false);
    };
    void result.then(done, (error: unknown) => {
      done();
      throw error;
    });
  };

  return { pending, active, shown: active && shown, click };
}
