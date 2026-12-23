import { useId, type ComponentProps, type ReactNode } from "react";

/** A block of a screen: a header band with its title and, on the right, a badge or an action. */
export function Panel({
  title,
  aside,
  level = 2,
  className,
  children,
  ...props
}: Omit<ComponentProps<"section">, "title"> & { title: ReactNode; aside?: ReactNode; level?: 2 | 3 | 4 }) {
  const id = useId();
  const Heading = `h${level}` as const;
  return (
    <section className={className ? `panel ${className}` : "panel"} aria-labelledby={props["aria-label"] ? undefined : id} {...props}>
      <header className="panel-head">
        <Heading id={id}>{title}</Heading>
        {aside ? <div className="panel-aside">{aside}</div> : null}
      </header>
      <div className="panel-body">{children}</div>
    </section>
  );
}
