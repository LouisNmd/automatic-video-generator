import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { RunDetail } from "../../api/client";
import { RewritePanel } from "./RewritePanel";

const detail = (extra: Record<string, unknown> = {}) => ({ id: "run", scenes: [], review: null, rewrite: null, ...extra }) as unknown as RunDetail;

const show = (value: RunDetail, instructions = "", onRewrite = vi.fn()) => {
  render(
    <RewritePanel
      detail={value}
      busy={false}
      instructions={instructions}
      onInstructions={() => {}}
      onRewrite={onRewrite}
      beforeSave={async () => true}
      onSaved={() => {}}
    />,
  );
  return onRewrite;
};

describe("RewritePanel", () => {
  it("shows the field without any point, with the button disabled and the reason", () => {
    show(detail());
    expect(screen.getByLabelText("Consignes de réécriture")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Demander la réécriture" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Écrivez une consigne/)).toBeTruthy();
  });

  it("can leave the points of the reading out", () => {
    const onRewrite = show(detail({ review: { outdated: false, issues: [{}], missed: [] } }), "plus vif");
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Demander la réécriture" }));
    expect(onRewrite).toHaveBeenCalledWith(false);
  });

  it("accepts linked scenes together, between their neighbours", () => {
    const scene = (index: number) => ({ index, before: "a", after: "b", group: 3 });
    show(
      detail({
        scenes: [{ index: 0, text: "Le début." }],
        rewrite: { scenes: [scene(1), scene(2)], instructions: "plus vif" },
      }),
    );
    expect(screen.getByRole("button", { name: "Accepter ensemble les scènes 2 et 3" })).toBeTruthy();
    expect(screen.getByText(/Le début\./)).toBeTruthy();
    expect(screen.getByText(/Votre consigne : plus vif/)).toBeTruthy();
  });
});
