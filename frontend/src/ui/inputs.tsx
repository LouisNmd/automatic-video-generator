import { useRef, type ComponentProps, type ReactNode } from "react";
import { Button, type ButtonVariant } from "./Button";

/*
 * Thin wrappers: `id` and `aria-*` go to the control itself, so each of them works inside <Field>.
 */

export function TextInput({ type = "text", ...props }: ComponentProps<"input">) {
  return <input type={type} {...props} />;
}

export function NumberInput(props: Omit<ComponentProps<"input">, "type">) {
  return <input type="number" {...props} />;
}

export function Select(props: ComponentProps<"select">) {
  return <select {...props} />;
}

type ChoiceProps = Omit<ComponentProps<"input">, "type"> & {
  /** Words next to the box; without them, name the control with <Field> or `aria-label`. */
  label?: ReactNode;
};

function Choice({ type, label, ...props }: ChoiceProps & { type: "checkbox" | "radio" }) {
  const box = <input type={type} {...props} />;
  return label === undefined ? (
    box
  ) : (
    <label className="choice">
      {box}
      <span>{label}</span>
    </label>
  );
}

export const Checkbox = (props: ChoiceProps) => <Choice type="checkbox" {...props} />;
export const Radio = (props: ChoiceProps) => <Choice type="radio" {...props} />;

/** A button that opens the file window of macOS; the native field stays hidden. */
export function FileButton({
  accept,
  multiple,
  onFiles,
  children,
  variant,
  size,
  disabled,
  ...button
}: {
  accept?: string;
  multiple?: boolean;
  onFiles: (files: File[]) => void;
  children: ReactNode;
  variant?: ButtonVariant;
  size?: "normal" | "small";
  disabled?: boolean;
  id?: string;
  title?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button {...button} variant={variant} size={size} disabled={disabled} onClick={() => input.current?.click()}>
        {children}
      </Button>
      <input
        ref={input}
        type="file"
        hidden
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = ""; // the same file can be chosen again
          if (files.length) onFiles(files);
        }}
      />
    </>
  );
}

/** The native file field, where the screen shows it (else `FileButton`). */
export function FileInput(props: Omit<ComponentProps<"input">, "type">) {
  return <input type="file" {...props} />;
}

/** A bare range; a setting saved on release is a `Slider`. */
export function RangeInput(props: Omit<ComponentProps<"input">, "type">) {
  return <input type="range" {...props} />;
}
