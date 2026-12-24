import { useRef, useState } from "react";
import { Disclosure } from "../../ui/Disclosure";

/** « Plus d'actions »: the free actions in one menu (a native ``details``: Enter and Space open it, Escape closes it). */
export function MoreActions({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDetailsElement>(null);
  return (
    <Disclosure
      ref={ref}
      className="more-actions"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          setOpen(false);
          ref.current?.querySelector("summary")?.focus();
        }
      }} title="Plus d'actions" summaryProps={{ "className": "small", "aria-expanded": open, "aria-label": label }}>
      <div className="actions">{children}</div>
    </Disclosure>
  );
}
