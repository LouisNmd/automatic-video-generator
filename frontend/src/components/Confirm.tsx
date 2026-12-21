import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { ApiError, type Plan } from "../api/client";
import { formatEur, formatUsd } from "../format";

interface Request {
  title: string;
  /** Null for a question without a cost (« Enregistrer ? »). */
  plan: Plan | null;
  /** The sentence of a question without a cost. */
  message?: string;
  confirmLabel?: string;
  /** Extra warning shown above the plan (e.g. "keeping false claims"). */
  warning?: string;
  resolve: (ok: boolean) => void;
}

type Ask = (title: string, plan: Plan, warning?: string) => Promise<boolean>;

/** A yes/no question without a cost. */
type AskText = (title: string, message: string, confirmLabel?: string) => Promise<boolean>;

/** What to do with unsaved changes before an action (#311). */
export type UnsavedAnswer = "save" | "discard" | "cancel";

const ConfirmContext = createContext<Ask>(async () => false);
const UnsavedContext = createContext<() => Promise<UnsavedAnswer>>(async () => "cancel");
const TextContext = createContext<AskText>(async () => false);

/** Shows what an action will redo and its estimated cost, and waits for an explicit yes. */
export function ConfirmProvider({ children, usdToEur = 0.925 }: { children: ReactNode; usdToEur?: number }) {
  const [request, setRequest] = useState<Request | null>(null);
  const ask = useCallback<Ask>(
    (title, plan, warning) => new Promise<boolean>((resolve) => setRequest({ title, plan, warning, resolve })),
    [],
  );
  const askText = useCallback<AskText>(
    (title, message, confirmLabel) =>
      new Promise<boolean>((resolve) => setRequest({ title, plan: null, message, confirmLabel, resolve })),
    [],
  );
  const [unsaved, setUnsaved] = useState<{ resolve: (answer: UnsavedAnswer) => void } | null>(null);
  const askUnsaved = useCallback(() => new Promise<UnsavedAnswer>((resolve) => setUnsaved({ resolve })), []);
  const answer = (value: UnsavedAnswer) => {
    unsaved?.resolve(value);
    setUnsaved(null);
  };
  const close = (ok: boolean) => {
    request?.resolve(ok);
    setRequest(null);
  };
  const plan = request?.plan;
  const range =
    plan && plan.usd_low !== plan.usd_high
      ? `${formatUsd(plan.usd_low)} à ${formatUsd(plan.usd_high)}`
      : formatUsd(plan?.usd_high ?? 0);
  return (
    <ConfirmContext.Provider value={ask}>
      <TextContext.Provider value={askText}>
        <UnsavedContext.Provider value={askUnsaved}>{children}</UnsavedContext.Provider>
      </TextContext.Provider>
      {unsaved ? (
        <div className="modal-backdrop" onKeyDown={(e) => e.key === "Escape" && answer("cancel")}>
          <div className="modal" role="dialog" aria-modal="true" aria-label="Modifications non enregistrées">
            <h3>Vous avez des modifications non enregistrées</h3>
            <p>Elles ne sont pas dans la version que les étapes utilisent.</p>
            <div className="actions end">
              <button onClick={() => answer("cancel")}>Annuler</button>
              <button onClick={() => answer("discard")}>Continuer sans enregistrer</button>
              <button className="primary" onClick={() => answer("save")} autoFocus>
                Enregistrer puis continuer
              </button>
            </div>
          </div>
        </div>
      ) : null}
      {request && !plan ? (
        <div className="modal-backdrop">
          <div className="modal" role="dialog" aria-modal="true" aria-label={request.title}>
            <h3>{request.title}</h3>
            <p>{request.message}</p>
            <div className="actions end">
              <button onClick={() => close(false)}>Annuler</button>
              <button className="primary" onClick={() => close(true)} autoFocus>
                {request.confirmLabel ?? "Confirmer"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
      {request && plan ? (
        <div className="modal-backdrop">
          <div className="modal" role="dialog" aria-modal="true" aria-label={request.title}>
            <h3>{request.title}</h3>
            {request.warning ? <p className="warn">{request.warning}</p> : null}
            {(plan.warnings ?? []).map((text) => (
              <p key={text} className="warn" role="alert">
                {text}
              </p>
            ))}
            {(plan.items ?? []).length ? (
              <table className="totals">
                <tbody>
                  {(plan.items ?? []).map((item, i) => (
                    <tr key={i}>
                      <td>{item.label}</td>
                      <td>
                        {item.usd_high > 0
                          ? item.usd_low !== item.usd_high
                            ? `${formatUsd(item.usd_low)} – ${formatUsd(item.usd_high)}`
                            : formatUsd(item.usd_high)
                          : "gratuit"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
            <p className="big">
              Coût estimé : {range}{" "}
              <span className="muted small">(≈ {formatEur((plan.usd_high ?? 0) * usdToEur)})</span>
            </p>
            {(plan.notes ?? []).map((note) => (
              <p key={note} className="small muted">
                {note}
              </p>
            ))}
            <p className="small muted">Estimation d'après la grille tarifaire des réglages ; la facture réelle peut différer.</p>
            <div className="actions end">
              <button onClick={() => close(false)}>Annuler</button>
              <button className="primary" onClick={() => close(true)} autoFocus>
                Confirmer
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </ConfirmContext.Provider>
  );
}

export const useConfirm = () => useContext(ConfirmContext);
export const useAskUnsaved = () => useContext(UnsavedContext);
export const useConfirmText = () => useContext(TextContext);

/**
 * Sends an action unconfirmed; if the server answers that it is paid (409 with its plan), asks the user and
 * sends it again confirmed. Returns null when the user declined.
 */
export async function withConfirmation<T>(
  ask: Ask,
  title: string,
  send: (confirmed: boolean) => Promise<T>,
  warning?: string,
): Promise<T | null> {
  try {
    return await send(false);
  } catch (e) {
    const plan = e instanceof ApiError && e.status === 409 ? (e.body.plan as Plan | undefined) : undefined;
    if (!plan) throw e;
    return (await ask(title, plan, warning)) ? send(true) : null;
  }
}
