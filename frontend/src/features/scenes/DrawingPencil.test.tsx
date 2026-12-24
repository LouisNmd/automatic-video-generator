/// <reference types="vite/client" />
import { cleanup, render, screen } from "@testing-library/react";
import css from "../../styles.css?raw";
import { afterEach, describe, expect, it } from "vitest";
import { Thumb } from "./Engine2DPanel";

const layer = { id: "scene:1", name: "Scène 2" };
const show = (url: string | null) => render(<Thumb layer={layer} url={url} making waiting={false} width="4rem" />);

afterEach(cleanup);

describe("the pencil of a drawing being made (#390)", () => {
  it("keeps its room in the page, with or without an image", () => {
    const { container } = show(null);
    expect(container.querySelector(".thumb-stage > .thumb-pencil")).toBeTruthy();
    expect(css).not.toMatch(/\.thumb-pencil\s*\{[^}]*position:\s*absolute/);
    cleanup();
    const { container: redraw } = show("x.png");
    const stage = redraw.querySelector(".thumb-stage");
    expect([...(stage?.children ?? [])].map((e) => e.tagName)).toEqual(["IMG", "SPAN"]);
    expect(css).toContain(".thumb-stage > * { grid-area: 1 / 1; }");
  });

  it("starts the stroke at the length of its dashes, and follows it", () => {
    const dash = /\.image-loading-stroke \{[^}]*stroke-dasharray: (\d+)/.exec(css)?.[1];
    expect(dash).toBe("79");
    expect(css).toContain(`@keyframes loading-draw { 0% { stroke-dashoffset: ${dash}; }`);
    expect(css).toContain("70%, 100% { transform: translate(32px, -12px); }");
  });

  it("names the drawing, never its identifier", () => {
    show("x.png");
    expect(screen.getByAltText("Calque Scène 2 (en cours de dessin)")).toBeTruthy();
    expect(document.body.innerHTML).not.toContain("scene:1");
  });
});
