import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

/**
 * A window over the page: the focus goes in, Tab stays in, Escape closes it, and the focus goes back where it
 * was. A control with `autoFocus` keeps the first focus.
 */
export function Dialog({
  label,
  onClose,
  className,
  children,
}: {
  /** The accessible name of the window. */
  label: string;
  /** Escape; without it the window cannot be left that way. */
  onClose?: () => void;
  className?: string;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  // Read while rendering: an `autoFocus` of the content moves the focus before any effect runs.
  const [opener] = useState(() => document.activeElement as HTMLElement | null);

  useEffect(() => {
    if (!box.current?.contains(document.activeElement)) box.current?.focus();
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, [opener]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      onClose?.();
    }
    if (e.key !== "Tab") return;
    const items = Array.from(box.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (!first) e.preventDefault();
    else if (e.shiftKey && (active === first || active === box.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  };

  // At the root of the document: inside a menu or a sticky block, its level would only count within it (#439).
  return createPortal(
    <div className="modal-backdrop" onKeyDown={onKeyDown}>
      <div className={className ? `modal ${className}` : "modal"} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} ref={box}>
        {children}
      </div>
    </div>,
    document.body,
  );
}
