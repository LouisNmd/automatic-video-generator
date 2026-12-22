/// <reference types="vite/client" />
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Field } from "./Field";
import { TextArea } from "./TextArea";

// jsdom lays nothing out (no border, no padding): each line of text is 21 px high, plus 14 of padding.
beforeEach(() => {
  Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", {
    configurable: true,
    get(this: HTMLTextAreaElement) {
      return this.value.split("\n").length * 21 + 14;
    },
  });
});
afterEach(() => {
  delete (HTMLTextAreaElement.prototype as { scrollHeight?: number }).scrollHeight;
});

const lines = (n: number) => Array(n).fill("a").join("\n");

function Demo() {
  const [value, setValue] = useState("a");
  return (
    <>
      <TextArea aria-label="texte" value={value} onChange={(e) => setValue(e.target.value)} />
      <button onClick={() => setValue(lines(8))}>proposer</button>
    </>
  );
}

describe("TextArea", () => {
  const box = () => screen.getByLabelText("texte") as HTMLTextAreaElement;

  it("follows the text typed or set by the program, up to 12 lines", () => {
    render(<Demo />);
    fireEvent.change(box(), { target: { value: lines(4) } });
    expect(box().style.height).toBe("98px");
    fireEvent.click(screen.getByRole("button"));
    expect(box().style.height).toBe("182px");
    fireEvent.change(box(), { target: { value: lines(30) } });
    expect(box().style.height).toBe("252px");
    expect(box().style.overflowY).toBe("auto");
  });

  it("keeps a height set by hand", () => {
    render(<Demo />);
    box().style.height = "300px";
    fireEvent.change(box(), { target: { value: lines(2) } });
    expect(box().style.height).toBe("300px");
  });
});

describe("Field", () => {
  it("links the help without lengthening the name", () => {
    render(
      <Field label="Titre" hint="facultatif">
        <input />
      </Field>,
    );
    const input = screen.getByLabelText("Titre");
    expect(document.getElementById(input.getAttribute("aria-describedby") ?? "")?.textContent).toBe("facultatif");
  });

  it("is the only way to write a multi-line field", () => {
    const sources = import.meta.glob("../**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const raw = Object.entries(sources)
      .filter(([path, code]) => !path.endsWith("TextArea.tsx") && !path.endsWith(".test.tsx") && code.includes("<textarea"))
      .map(([path]) => path);
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    expect(raw).toEqual([]);
  });
});
