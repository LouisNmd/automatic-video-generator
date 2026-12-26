import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SceneView } from "../../api/client";
import { ArchivePanel } from "./ArchivePanel";

const scene = { index: 1 } as unknown as SceneView;

afterEach(() => vi.unstubAllGlobals());

describe("ArchivePanel", () => {
  it("lists the found pictures with their licence and author as text", async () => {
    const picture = {
      title: "Le pont",
      title_key: "File:Le pont.jpg",
      author: "Jean Durand",
      license: "CC BY-SA 4.0",
      page_url: "https://commons.wikimedia.org/wiki/File:Le_pont.jpg",
      thumbnail: "https://upload.wikimedia.org/t.jpg",
      width: 2000,
      height: 1500,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ pictures: [picture] }), { status: 200 })),
    );
    render(<ArchivePanel base="/api/runs/r" scene={scene} busy={false} onChanged={vi.fn()} onJob={vi.fn()} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "pont" } });
    fireEvent.click(screen.getByRole("button", { name: "Chercher une archive" }));
    expect(await screen.findByText(/Jean Durand · CC BY-SA 4.0/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Utiliser cette image" })).toBeTruthy();
  });

  it("says that a chosen archive waits for the next assembly (#504)", () => {
    const archived = { index: 1, archive: { credit_text: "Le pont, Jean Durand" } } as unknown as SceneView;
    const panel = (notAssembled: boolean) => (
      <ArchivePanel base="/api/runs/r" scene={archived} busy={false} notAssembled={notAssembled} onChanged={vi.fn()} onJob={vi.fn()} />
    );
    const { rerender } = render(panel(true));
    expect(screen.getByText("Elle apparaîtra au prochain assemblage (gratuit).")).toBeTruthy();
    rerender(panel(false));
    expect(screen.queryByText(/prochain assemblage/)).toBeNull();
  });
});
