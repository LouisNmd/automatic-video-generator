import type { ComponentProps, ReactNode } from "react";

/** A block folded under its title (`<details>`), for what is not needed at first sight. */
export function Disclosure({ title, className, children, ...props }: Omit<ComponentProps<"details">, "title"> & { title: ReactNode }) {
  return (
    <details className={className ? `disclosure ${className}` : "disclosure"} {...props}>
      <summary>{title}</summary>
      {children}
    </details>
  );
}
