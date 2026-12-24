import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { ApiError, type Plan } from "../api/client";
import { formatEur, formatUsd } from "../format";
import { Button } from "../ui/Button";
import { WaitingOnPerson } from "../ui/pending";
import { Dialog } from "../ui/Dialog";
import { Table } from "../ui/Table";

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
  // One question at a time: the one a new question replaces is answered « no », so nothing paid starts without its
  // own « Confirmer » (#439).
  const open = useCallback((next: Request) => {
    setRequest((previous) => {
      previous?.resolve(false);
      return next;
    });
  }, []);
  const ask = useCallback<Ask>(
    (title, plan, warning) => new Promise<boolean>((resolve) => open({ title, plan, warning, resolve })),
    [open],
  );
  const askText = useCallback<AskText>(
    (title, message, confirmLabel) =>
      new Promise<boolean>((resolve) => open({ title, plan: null, message, confirmLabel, resolve })),
    [open],
  );
  const [unsaved, setUnsaved] = useState<{ resolve: (answer: UnsavedAnswer) => void } | null>(null);
  const askUnsaved = useCallback(
    () =>
      new Promise<UnsavedAnswer>((resolve) =>
        setUnsaved((previous) => {
          previous?.resolve("cancel");
          return { resolve };
        }),
      ),
    [],
  );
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
        <UnsavedContext.Provider value={askUnsaved}>
          <WaitingOnPerson.Provider value={!!request || !!unsaved}>{children}</WaitingOnPerson.Provider>
        </UnsavedContext.Provider>
      </TextContext.Provider>
      {unsaved ? (
        <Dialog label="Modifications non enregistrées" onClose={() => answer("cancel")}>
            <h3>Vous avez des modifications non enregistrées</h3>
            <p>Elles ne sont pas dans la version que les étapes utilisent.</p>
            <div className="actions end">
              <Button onClick={() => answer("cancel")}>Annuler</Button>
              <Button onClick={() => answer("discard")}>Continuer sans enregistrer</Button>
              <Button variant="primary" onClick={() => answer("save")} autoFocus>
                Enregistrer puis continuer
              </Button>
            </div>
        </Dialog>
      ) : null}
      {request && !plan ? (
        <Dialog label={request.title} onClose={() => close(false)}>
            <h3>{request.title}</h3>
            <p>{request.message}</p>
            <div className="actions end">
              <Button onClick={() => close(false)}>Annuler</Button>
              <Button variant="primary" onClick={() => close(true)} autoFocus>
                {request.confirmLabel ?? "Confirmer"}
              </Button>
            </div>
        </Dialog>
      ) : null}
      {request && plan ? (
        <Dialog label={request.title} onClose={() => close(false)}>
            <h3>{request.title}</h3>
            {request.warning ? <p className="warn">{request.warning}</p> : null}
            {(plan.warnings ?? []).map((text) => (
              <p key={text} className="warn" role="alert">
                {text}
              </p>
            ))}
            {(plan.items ?? []).length ? (
              <Table className="totals">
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
              </Table>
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
              <Button onClick={() => close(false)}>Annuler</Button>
              <Button variant="primary" onClick={() => close(true)} autoFocus>
                Confirmer
              </Button>
            </div>
        </Dialog>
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
