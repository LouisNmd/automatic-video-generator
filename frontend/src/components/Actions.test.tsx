import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api, json, type JobEvent, type Plan } from "../api/client";
import { ConfirmProvider, useConfirm, withConfirmation } from "./Confirm";
import { JobPanel, summarise } from "./JobPanel";

const plan: Plan = {
  action: "animate",
  items: [{ step: "clips", label: "Clips magi-2 : scènes 0, 1 (10 s)", count: 2, usd_low: 0.8, usd_high: 0.8 }],
  usd_low: 0.8,
  usd_high: 0.8,
  notes: ["Une tâche de clip est facturée dès sa création"],
  paid: true,
};

function Animate({ onDone }: { onDone: (r: unknown) => void }) {
  const ask = useConfirm();
  return (
    <button
      onClick={async () =>
        onDone(await withConfirmation(ask, "Animer", (confirmed) => api("/api/runs/r/jobs", json("POST", { action: "animate", confirmed }))))
      }
    >
      Animer
    </button>
  );
}

test("a paid action is sent again only after the user confirmed its cost", async () => {
  const bodies: unknown[] = [];
  globalThis.fetch = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body));
    bodies.push(body);
    return body.confirmed
      ? new Response(JSON.stringify({ id: "job1" }), { status: 200 })
      : new Response(JSON.stringify({ detail: "Action payante", plan }), { status: 409 });
  }) as typeof fetch;
  const done = vi.fn();
  render(
    <ConfirmProvider>
      <Animate onDone={done} />
    </ConfirmProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Animer" }));
  const dialog = await screen.findByRole("dialog", { name: "Animer" });
  expect(dialog.textContent).toContain("Clips magi-2 : scènes 0, 1 (10 s)");
  expect(dialog.textContent).toContain("0,80 $");
  expect(bodies).toEqual([{ action: "animate", confirmed: false }]);
  await userEvent.click(screen.getByRole("button", { name: "Confirmer" }));
  await waitFor(() => expect(done).toHaveBeenCalledWith({ id: "job1" }));
  expect(bodies[1]).toEqual({ action: "animate", confirmed: true });
});

test("declining sends nothing more", async () => {
  let calls = 0;
  globalThis.fetch = vi.fn(async () => {
    calls += 1;
    return new Response(JSON.stringify({ detail: "Action payante", plan }), { status: 409 });
  }) as typeof fetch;
  const done = vi.fn();
  render(
    <ConfirmProvider>
      <Animate onDone={done} />
    </ConfirmProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Animer" }));
  await userEvent.click(await screen.findByRole("button", { name: "Annuler" }));
  await waitFor(() => expect(done).toHaveBeenCalledWith(null));
  expect(calls).toBe(1);
});

test("task events become step and scene progress", () => {
  const events = [
    { type: "step", step: "visuals", status: "started" },
    { type: "scene", step: "visuals", scene: 0, status: "reused" },
    { type: "scene", step: "visuals", scene: 1, status: "started" },
    { type: "scene", step: "visuals", scene: 1, status: "done" },
    { type: "log", level: "INFO", message: "ok" },
    { type: "step", step: "visuals", status: "done", detail: "3 images clés" },
  ] as JobEvent[];
  const summary = summarise(events);
  expect(summary.steps).toEqual([{ step: "visuals", status: "done", detail: "3 images clés", error: undefined }]);
  expect(summary.scenes.visuals).toEqual({ "0": "reused", "1": "done" });
  expect(summary.logs).toHaveLength(1);
});

test("a blocked fact-check offers to resume or to keep the text", async () => {
  globalThis.fetch = vi.fn(async () =>
    new Response(
      JSON.stringify({
        id: "j",
        label: "Reprendre",
        command: [],
        run: "r",
        status: "failed",
        started_at: "",
        events: [],
        stderr: [],
        error: { kind: "FactCheckBlocked", message: "Affirmations jugées fausses : scène 2" },
      }),
      { status: 200 },
    ),
  ) as typeof fetch;
  const resume = vi.fn();
  render(<JobPanel jobId="j" onResume={resume} />);
  expect(await screen.findByText("Affirmations jugées fausses : scène 2")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Maintenir le texte" }));
  expect(resume).toHaveBeenCalledWith(true);
});
