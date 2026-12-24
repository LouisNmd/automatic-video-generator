import { useEffect, useRef, useState } from "react";
import { api, json, runFileUrl, type JobView } from "../../api/client";
import type { components } from "../../api/schema";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { Button } from "../../ui/Button";

type Item = components["schemas"]["ReviewItem"];

/**
 * « Dessins à vérifier » (#275): the drawings the automatic check refused and that were kept all the same.
 * The server lists them (nothing is computed here); keeping one is free, drawing it again is paid and confirmed.
 */
export function LayersReview({
  run,
  items,
  busy,
  reload,
  onError,
  onJob,
}: {
  run: string;
  items: Item[];
  busy: boolean;
  reload: () => void;
  onError: (message: string | null) => void;
  onJob: (job: JobView) => void;
}) {
  const ask = useConfirm();
  const [note, setNote] = useState<string | null>(null);
  const acted = useRef<string | null>(null);
  const shown = useRef<string[]>([]);
  useEffect(() => {
    // A drawing that left the list without an action here (another plan type or mode): the old message is stale (#297).
    const ids = items.map((item) => item.id);
    if (shown.current.some((id) => !ids.includes(id) && id !== acted.current)) setNote(null);
    shown.current = ids;
  }, [items]);
  if (!items.length && !note) return null;
  const base = `/api/runs/${run}`;
  const fail = (e: unknown) => onError(e instanceof Error ? e.message : String(e));

  const keep = async (item: Item) => {
    onError(null);
    try {
      await api(`${base}/layers/keep`, json("PUT", { layer: item.id }));
      acted.current = item.id;
      setNote(`${item.name || item.id} : gardé tel quel, gratuitement.`);
      reload();
    } catch (e) {
      fail(e);
    }
  };

  const redraw = async (item: Item) => {
    onError(null);
    try {
      const job = await withConfirmation(ask, `Redessiner ${item.name || item.id}`, (confirmed) =>
        api<JobView>(`${base}/layers/redraw`, json("POST", { layers: [item.id], confirmed })),
      );
      if (job) onJob(job);
    } catch (e) {
      fail(e);
    }
  };

  return (
    <section className="card" role="status" aria-label="Dessins à vérifier">
      <h3>Dessins à vérifier ({items.length})</h3>
      {items.length ? (
        <>
          <p className="small">
            Le contrôle automatique a refusé ces dessins, mais ils sont gardés : regardez-les, puis gardez-les ou
            redessinez-les.
          </p>
          <ul className="layers">
            {items.map((item) => {
              const scenes = item.scenes ?? [];
              return (
                <li key={item.id} aria-label={`Dessin à vérifier ${item.name || item.id}`}>
                  {item.file ? (
                    <a href={runFileUrl(run, item.file, item.version ?? undefined)} target="_blank" rel="noreferrer">
                      <img
                        src={runFileUrl(run, item.file, item.version ?? undefined)}
                        alt={`Dessin à vérifier ${item.name || item.id}`}
                        style={{ maxWidth: "8rem" }}
                      />
                    </a>
                  ) : null}
                  <span className="small">
                    {item.name || item.id} ({scenes.length > 1 ? "scènes" : "scène"} {scenes.join(", ")}) :{" "}
                    {(item.reasons ?? []).join(" ; ") || "refusé"}
                  </span>{" "}
                  <Button size="small" disabled={busy} onClick={() => keep(item)}>
                    Garder ce dessin quand même
                  </Button>{" "}
                  <Button size="small" disabled={busy} onClick={() => redraw(item)}>
                    Redessiner
                  </Button>
                </li>
              );
            })}
          </ul>
        </>
      ) : null}
      {note ? <p className="small muted">{note}</p> : null}
    </section>
  );
}
