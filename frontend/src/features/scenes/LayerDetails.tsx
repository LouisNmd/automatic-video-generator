import type { components } from "../../api/schema";
import { layerImageUrl } from "../../api/engine2d";
import { ImageDrop } from "../../shared/Editors";
import { Disclosure } from "../../ui/Disclosure";
import { STATUS_TEXT, nameOf, type Layer } from "./engine2dModel";
import { Thumb } from "./Thumb";

interface Props {
  run: string;
  layers: Layer[];
  reason: string | null | undefined;
  note: string | null;
  report: components["schemas"]["RefusalReport"] | null;
  onOpenReport: () => void;
  busy: boolean;
  making: (id: string) => boolean;
  layerStatus: Record<string, string>;
  fileUrl: (layer: Layer) => string | null;
  /** A file replaced a drawing: the panel and the page read again. */
  onReplaced: () => void;
}

/** Folded: why this plan, the drawings (each can be replaced by a file) and the refusals of the checks. */
export function LayerDetails({
  run,
  layers: mine,
  reason,
  note,
  report,
  onOpenReport: loadReport,
  busy,
  making,
  layerStatus,
  fileUrl,
  onReplaced,
}: Props) {
  return (
    <Disclosure title={<>
        Pourquoi ce plan et dessins de la scène ({mine.length})
      </>} summaryProps={{ "className": "small" }}>
      {reason ? (
        <p className="small muted">Pourquoi : {reason}</p>
      ) : null}
      {note ? (
        <p className="small" role="status">
          {note}
        </p>
      ) : null}
      <ul className="layers">
        {mine.map((l) => (
          <li key={l.id} aria-label={`Dessin ${nameOf(l)}`}>
            <ImageDrop
              url={layerImageUrl(run, l.id)}
              disabled={busy}
              onDone={onReplaced}
            >
              <Thumb
                layer={l}
                url={fileUrl(l)}
                making={making(l.id)}
                waiting={layerStatus[l.id] === "waiting"}
                width="6rem"
              />
            </ImageDrop>
            <span className="small">
              {nameOf(l)} · {STATUS_TEXT[l.status] ?? l.status}
              {l.reasons.length ? ` (${l.reasons.join(" ; ")})` : ""}
            </span>
          </li>
        ))}
      </ul>
      <Disclosure
        onToggle={(e) => e.currentTarget.open && void loadReport()} title="Refus des contrôles dans cette vidéo" summaryProps={{ "className": "small" }}>
        {report && report.lines === 0 ? (
          <p className="small muted">Aucun refus enregistré.</p>
        ) : null}
        {(report?.kinds ?? []).map((k) => (
          <div key={k.kind} className="small">
            <strong>
              {k.kind} ({k.drawings} dessin{k.drawings > 1 ? "s" : ""})
            </strong>
            <ul>
              {(k.codes ?? []).map((c) => (
                <li key={c.code}>
                  {c.code} : {c.count} fois ({c.french})
                  {(c.measures ?? []).map((m) => (
                    <span key={m.name} className="muted">
                      {" "}
                      · {m.name} de {m.low} à {m.high} (médiane {m.median}
                      )
                    </span>
                  ))}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </Disclosure>
    </Disclosure>
  );
}
