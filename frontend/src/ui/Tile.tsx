import type { ComponentProps } from "react";

/** A thumbnail that can be chosen: the picture is never covered nor tinted, the frame and a mark say the choice. */
export function Tile({ selected, className, children, type = "button", ...props }: ComponentProps<"button"> & { selected: boolean }) {
  return (
    <button type={type} className={className ? `tile ${className}` : "tile"} aria-pressed={selected} {...props}>
      {children}
      <span className="tile-mark" aria-hidden="true">
        {selected ? "✓" : ""}
      </span>
    </button>
  );
}
