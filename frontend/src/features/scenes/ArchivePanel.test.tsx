import { act, fireEvent, render, screen } from "@testing-library/react";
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

  const searching = (answers: Response[]) => {
    const fetch = vi.fn(async () => answers.shift() ?? new Response("{}", { status: 500 }));
    vi.stubGlobal("fetch", fetch);
    render(<ArchivePanel base="/api/runs/r" scene={scene} busy={false} onChanged={vi.fn()} onJob={vi.fn()} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "pont" } });
    fireEvent.click(screen.getByRole("button", { name: "Chercher une archive" }));
    return fetch;
  };
  const busy = (retry_after: number | null = null) =>
    new Response(JSON.stringify({ detail: "Surchargé.", retry_after }), { status: 503 });

  it("waits and searches again when Commons is overloaded (#508)", async () => {
    vi.useFakeTimers();
    const fetch = searching([busy(), new Response(JSON.stringify({ pictures: [] }), { status: 200 })]);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText("Wikimedia est très demandé, nouvel essai…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(screen.getByText(/Aucune image utilisable/)).toBeTruthy();
    expect(screen.queryByText(/nouvel essai/)).toBeNull();
    vi.useRealTimers();
  });

  it("stops after three searches, keeps the words and links to Commons (#508)", async () => {
    vi.useFakeTimers();
    const fetch = searching([busy(), busy(), busy()]);
    await act(() => vi.advanceTimersByTimeAsync(7000));
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(screen.getByText("Surchargé.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeTruthy();
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("pont");
    const link = screen.getByRole("link", { name: "La même recherche sur Commons" });
    expect(link.getAttribute("href")).toContain("search=pont");
    vi.useRealTimers();
  });

  it("does not hang when asked to wait long (#508)", async () => {
    const fetch = searching([busy(60)]);
    expect(await screen.findByText("Surchargé.")).toBeTruthy();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("offers to turn the setting on, and asks nothing before (#506)", async () => {
    const fetch = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const onChanged = vi.fn();
    render(<ArchivePanel base="/api/runs/r" scene={scene} busy={false} enabled={false} onChanged={onChanged} onJob={vi.fn()} />);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Activer" }));
    expect(await screen.findByRole("textbox")).toBeTruthy();
    expect(fetch).toHaveBeenCalledWith("/api/settings/archive", expect.objectContaining({ method: "PUT" }));
    expect(onChanged).toHaveBeenCalled();
  });

  it("names the scene that holds the archive before any search (#506)", () => {
    const open = vi.fn();
    render(
      <ArchivePanel base="/api/runs/r" scene={scene} busy={false} blockers={[3]} onOpenScene={open} onChanged={vi.fn()} onJob={vi.fn()} />,
    );
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Scène 4" }));
    expect(open).toHaveBeenCalledWith(3);
  });
});
