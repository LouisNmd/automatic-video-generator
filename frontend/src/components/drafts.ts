import { createContext, useContext, useEffect, useState, type MutableRefObject } from "react";

/** Typed but not yet saved values, kept outside the components so that leaving a stage does not lose them. */
export const typed = new Map<string, { value: string; base: string }>();

/** A text draft: the value typed, else ``initial``; a draft written over an older server value is ignored. */
export function useDraft(key: string, initial: string): [string, (value: string) => void] {
  const [, refresh] = useState(0);
  const entry = typed.get(key);
  const value = entry && entry.base === initial ? entry.value : initial;
  const set = (next: string) => {
    if (next === initial) typed.delete(key);
    else typed.set(key, { value: next, base: initial });
    refresh((n) => n + 1);
  };
  return [value, set];
}

/** One editor with changes that are not saved yet (#311). */
export interface Draft {
  /** Saves it as its own button would; false when refused (nothing else is then sent). */
  save: () => Promise<boolean>;
  /** Throws the changes away. */
  discard: () => void;
}

export type DraftRegistry = MutableRefObject<Map<string, Draft>>;

export const DraftsContext = createContext<DraftRegistry | null>(null);

/**
 * Tells the page that an editor holds changes: it then asks before anything is sent to the server. ``dirty`` is a
 * comparison of values with what is saved, never « the editor is open ».
 */
export function useUnsaved(key: string, dirty: boolean, save: Draft["save"], discard: Draft["discard"]) {
  const registry = useContext(DraftsContext);
  // Registered again at every render: ``save`` must see the latest values.
  useEffect(() => {
    if (!registry) return;
    const drafts = registry.current;
    if (dirty) drafts.set(key, { save, discard });
    else drafts.delete(key);
    return () => {
      drafts.delete(key);
    };
  });
}

/** The page holding the unsaved changes, for what acts from outside it (the update closes the app, #366). */
let leaveGuard: (() => Promise<boolean>) | null = null;

export function useLeaveGuard(guard: () => Promise<boolean>) {
  useEffect(() => {
    leaveGuard = guard;
    return () => {
      if (leaveGuard === guard) leaveGuard = null;
    };
  });
}

/** False = do nothing: the person kept their changes and stopped. */
export const confirmLeaveAll = () => (leaveGuard ? leaveGuard() : Promise.resolve(true));
