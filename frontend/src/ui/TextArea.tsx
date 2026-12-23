import { useCallback, useEffect, useLayoutEffect, useRef, type ComponentProps } from "react";

/**
 * A multi-line field that grows with its text, up to `maxRows` lines, then scrolls (#363).
 * In JavaScript because Safari 15 has no `field-sizing`. A height set by hand (resize handle) is kept.
 */
export function TextArea({ maxRows = 12, rows = 3, ...props }: ComponentProps<"textarea"> & { maxRows?: number }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  /** The height written by the last fit: any other one was set by the person. */
  const written = useRef("");
  const width = useRef(0);

  const fit = useCallback(() => {
    const box = ref.current;
    if (!box || (written.current && box.style.height !== written.current)) return;
    const scroll = window.scrollY;
    const before = box.style.height;
    box.style.height = "auto";
    const content = box.scrollHeight;
    if (!content) {
      box.style.height = before; // hidden (closed <details>…): measured when it is shown
      return;
    }
    const style = window.getComputedStyle(box);
    const px = (value: string, fallback: number) => (value.endsWith("px") ? parseFloat(value) : fallback);
    const border = px(style.borderTopWidth, 1) + px(style.borderBottomWidth, 1);
    const padding = px(style.paddingTop, 7) + px(style.paddingBottom, 7);
    const limit = px(style.lineHeight, 21) * maxRows + padding + border;
    box.style.height = `${Math.min(content + border, limit)}px`;
    box.style.overflowY = content + border > limit ? "auto" : "hidden";
    written.current = box.style.height;
    // Shrinking the box to measure it must not move the page while typing.
    if (window.scrollY !== scroll) window.scrollTo(window.scrollX, scroll);
  }, [maxRows]);

  useLayoutEffect(fit, [fit, props.value]);

  // A new width (window, column) or a field that becomes visible changes the number of lines.
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width === width.current) return;
      width.current = entry.contentRect.width;
      fit();
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [fit]);

  return <textarea ref={ref} rows={rows} {...props} />;
}
