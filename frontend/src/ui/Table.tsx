import type { ComponentProps } from "react";

/** A table of figures or of settings; `className` says which columns it holds. */
export function Table({ className, ...props }: ComponentProps<"table">) {
  return <table className={className ? `table ${className}` : "table"} {...props} />;
}
