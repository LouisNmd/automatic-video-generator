import type { ComponentProps } from "react";

export type ButtonVariant = "primary" | "default" | "quiet" | "danger";

type ButtonProps = ComponentProps<"button"> & {
  /** One `primary` per screen; `danger` for deletions only. */
  variant?: ButtonVariant;
  size?: "normal" | "small";
  /** The action is going on: the button cannot be pressed again and says so. */
  busy?: boolean;
};

const classes = (...names: (string | false | undefined)[]) => names.filter(Boolean).join(" ") || undefined;

/** The button of the app. `type="button"` unless said otherwise, so it never submits a form by surprise. */
export function Button({ variant = "default", size = "normal", busy = false, className, type = "button", disabled, ...props }: ButtonProps) {
  return (
    <button
      type={type}
      className={classes(variant !== "default" && variant, size === "small" && "small", busy && "busy", className)}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...props}
    />
  );
}

/** A text action that looks like a link (it does something on the page; a real address stays an `<a>`). */
export function LinkButton({ className, type = "button", ...props }: ComponentProps<"button">) {
  return <button type={type} className={classes("link", className)} {...props} />;
}
