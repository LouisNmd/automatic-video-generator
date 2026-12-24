import type { ReactNode } from "react";

/** The turning circle alone, or with what is awaited (« Chargement… »). */
export function Spinner({ children, className }: { children?: ReactNode; className?: string }) {
  return (
    <span role="status" className={className ? `spinner ${className}` : "spinner"} aria-label={children ? undefined : "Chargement…"}>
      {children}
    </span>
  );
}
