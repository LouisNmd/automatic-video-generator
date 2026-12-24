import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { RunPage } from "./RunPage";

const entry = {
  id: 1,
  source: "new",
  text: "Il garde la clé.",
  family: "defies_sense",
  form: "statement",
  shot: { frame: "A man", motion: "He walks", characters: [], camera: "static", light: "dawn" },
  staging: {},
  sound: "",
  sound_fr: "",
  image_fr: "Un homme tient une clé.",
  open_question: "",
  answered_in_scene: 0,
  edits: [],
  status: "finalist",
  reasons: [],
};

const hook = (found: boolean) => ({
  enabled: true,
  found,
  unreadable: false,
  weak_subject: false,
  reason: "",
  warnings: [],
  current: "Un roi pose sa plume.",
  rest: "",
  finalists: found ? [{ entry, recipe: "", recipe_label: "", edit_count: 0, essential_count: 0, edits: [] }] : [],
  current_card: null,
  others: [],
  previous: [],
  choice: null,
  reverification: { status: "none", scenes: [], problems: [] },
  can_revert: false,
});

const detail = (version: string, found: boolean) => ({
  id: "run1",
  topic: "Le roi",
  version,
  hook_to_choose: found,
  steps: {},
  published: [],
  hashtags: [],
  cast: [],
  scenes: [],
  locked: false,
  cost_usd: 0,
  max_scene_words: 18,
  max_hook_words: 12,
  target_duration: [35, 50],
  stages: [{ stage: "hook", label: "Accroche", status: "ready", reason: null, validated_at: null, accepted: false }],
});

/** The events of the run, fired by hand: the end of a task is one « changed ». */
let changed: () => void = () => undefined;
class Events {
  addEventListener(type: string, listener: () => void) {
    if (type === "changed") changed = listener;
  }
  close() {}
}

afterEach(() => vi.unstubAllGlobals());

test("the finalists show as soon as the search ends, and searching again is no longer the main action", async () => {
  let found = false;
  vi.stubGlobal("EventSource", Events);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: RequestInfo | URL) => {
      const path = new URL(String(url), "http://localhost").pathname;
      if (path.startsWith("/api/jobs") || path === "/api/clips/models") return new Response("[]", { status: 200 });
      if (path.endsWith("/hook")) return new Response(JSON.stringify(hook(found)), { status: 200 });
      if (path.endsWith("/plan"))
        return new Response(JSON.stringify({ items: [], usd_low: 0.31, usd_high: 0.45, notes: [], paid: true }), { status: 200 });
      return new Response(JSON.stringify(detail(found ? "v2" : "v1", found)), { status: 200 });
    }),
  );
  render(<RunPage id="run1" stage="hook" />);
  expect(await screen.findByText(/Aucune recherche faite/)).toBeTruthy();

  found = true;
  changed();

  expect(await screen.findByText("Il garde la clé.")).toBeTruthy();
  expect(screen.getByText("Choisissez une accroche ci-dessus, ou gardez l'actuelle.")).toBeTruthy();
  const again = screen.getAllByRole("button", { name: /Proposer d'autres accroches/ });
  for (const button of again) expect(button.className).not.toContain("primary");
  expect(screen.queryByRole("button", { name: /Chercher des accroches/ })).toBeNull();
});
