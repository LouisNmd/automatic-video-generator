import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Button } from "../ui/Button";

/** Closer than this to the end (px), the box counts as « at the end » and follows the new lines. */
const NEAR_END = 24;

/**
 * The log of a task (#301): opens on its last line and follows the new ones, unless the person scrolled up to read,
 * in which case a button brings them back.
 */
export function LogView({ lines, stderr }: { lines: { level: string; message: string }[]; stderr?: string[] | null }) {
  const box = useRef<HTMLPreElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);
  // The lines are only ever added: their number says whether they changed (thousands of them are possible).
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const text = useMemo(() => lines.map((l) => `${l.level.padEnd(8)} ${l.message}`).join("\n"), [lines.length]);
  const errors = stderr?.length ? "\n--- sortie d'erreur ---\n" + stderr.join("\n") : "";

  const toEnd = () => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
    following.current = true;
    setAway(false);
  };

  useLayoutEffect(() => {
    if (following.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text, errors]);

  const scrolled = () => {
    const el = box.current;
    if (!el) return;
    following.current = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_END;
    setAway(!following.current);
  };

  return (
    <div className="log-view">
      <pre className="log" ref={box} onScroll={scrolled}>
        {text}
        {errors}
      </pre>
      {away ? (
        <Button size="small" className="log-end" onClick={toEnd}>
          Aller à la fin du journal
        </Button>
      ) : null}
    </div>
  );
}
