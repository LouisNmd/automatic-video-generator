import type { ComponentProps } from "react";
import { GLYPHS, type Tone } from "./tone";

/** A short state next to a title or a picture. `solid`: filled, to stand out over a picture. */
export function Badge({ tone = "neutral", solid = false, className, children, ...props }: ComponentProps<"span"> & { tone?: Tone; solid?: boolean }) {
  return (
    <span className={["tag", `tone-${tone}`, solid && "tag-solid", className].filter(Boolean).join(" ")} {...props}>
      {GLYPHS[tone] ? <span aria-hidden="true">{GLYPHS[tone]} </span> : null}
      {children}
    </span>
  );
}
