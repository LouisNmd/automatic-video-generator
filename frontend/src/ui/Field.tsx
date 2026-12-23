import { cloneElement, useId, type ReactElement, type ReactNode } from "react";

type ControlProps = { id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean | "true" | "false" };

/**
 * One form field (#363): title, help below it, the control, then the error and the counter.
 * The help is linked by `aria-describedby`, so it does not lengthen the accessible name of the control.
 */
export function Field({
  label,
  hint,
  error,
  counter,
  className,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  counter?: ReactNode;
  className?: string;
  children: ReactElement<ControlProps>;
}) {
  const auto = useId();
  const id = children.props.id ?? auto;
  const described = [children.props["aria-describedby"], hint ? `${id}-hint` : null, error ? `${id}-error` : null]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={className ? `field ${className}` : "field"}>
      <label htmlFor={id}>{label}</label>
      {hint ? (
        <span id={`${id}-hint`} className="hint">
          {hint}
        </span>
      ) : null}
      {cloneElement(children, { id, "aria-describedby": described || undefined, ...(error ? { "aria-invalid": true } : {}) })}
      {error ? (
        <span id={`${id}-error`} className="error small">
          {error}
        </span>
      ) : null}
      {counter ? <span className="hint">{counter}</span> : null}
    </div>
  );
}
