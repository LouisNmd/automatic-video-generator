import type { ComponentProps } from "react";
import { useWaiting } from "./pending";

export type ButtonVariant = "primary" | "default" | "quiet" | "danger";

type ButtonProps = ComponentProps<"button"> & {
  /** One `primary` per screen; `danger` for deletions only. */
  variant?: ButtonVariant;
  size?: "normal" | "small";
  /** The action is going on (a task of the video): the button cannot be pressed again and says so. */
  busy?: boolean;
};

const classes = (...names: (string | false | undefined)[]) => names.filter(Boolean).join(" ") || undefined;

/**
 * The button of the app. `type="button"` unless said otherwise, so it never submits a form by surprise. When
 * `onClick` returns a promise, the button shows that it waits and ignores clicks until it settles (#437).
 */
export function Button({
  variant = "default",
  size = "normal",
  busy = false,
  className,
  type = "button",
  disabled,
  onClick,
  ...props
}: ButtonProps) {
  const wait = useWaiting(onClick, busy);
  return (
    <button
      type={type}
      className={classes(variant !== "default" && variant, size === "small" && "small", wait.shown && "busy", className)}
      // Not `disabled` while waiting: the focus would be lost, and a dialog could not give it back.
      disabled={disabled && !wait.active}
      aria-disabled={wait.active || undefined}
      aria-busy={wait.shown || undefined}
      onClick={wait.click}
      {...props}
    />
  );
}

/** A text action that looks like a link (it does something on the page; a real address stays an `<a>`). */
export function LinkButton({ className, type = "button", disabled, onClick, ...props }: ComponentProps<"button">) {
  const wait = useWaiting(onClick, false);
  return (
    <button
      type={type}
      className={classes("link", wait.shown && "busy", className)}
      disabled={disabled && !wait.active}
      aria-disabled={wait.active || undefined}
      aria-busy={wait.shown || undefined}
      onClick={wait.click}
      {...props}
    />
  );
}
