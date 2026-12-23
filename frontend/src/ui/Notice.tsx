import type { ComponentProps } from "react";
import { GLYPHS, type Tone } from "./tone";

/** A message inside a screen. An error is announced at once (`role="alert"`), the rest politely. */
export function Notice({ tone = "neutral", className, children, ...props }: ComponentProps<"div"> & { tone?: Tone }) {
  return (
    <div className={["callout", `tone-${tone}`, className].filter(Boolean).join(" ")} role={tone === "error" ? "alert" : "status"} {...props}>
      {GLYPHS[tone] ? (
        <span className="callout-mark" aria-hidden="true">
          {GLYPHS[tone]}
        </span>
      ) : null}
      <div>{children}</div>
    </div>
  );
}
