import { useCallback, useEffect, useState } from "react";
import { api, json, type BalancesView } from "../../api/client";
import { formatDate, formatEur, formatUsd } from "../../format";
import { Button } from "../../ui/Button";
import { TextInput } from "../../ui/inputs";
import { Badge } from "../../ui/Badge";
import { Panel } from "../../ui/Panel";

type Balance = BalancesView["balances"][number];

const STATUS_CLASS: Record<string, string> = { missing_key: "muted", not_entered: "muted", denied: "warn", error: "warn" };

/** The remaining balance at each paid provider (#125): real where an API gives it, estimated elsewhere. */
export function BalancesBlock() {
  const [data, setData] = useState<BalancesView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    setBusy(true);
    return api<BalancesView>("/api/balances?refresh=true")
      .then(
        (view) => {
          setData(view);
          setError(null);
        },
        (e: Error) => setError(e.message),
      )
      .finally(() => setBusy(false));
  }, []);

  useEffect(() => {
    api<BalancesView>("/api/balances").then(setData, (e: Error) => setError(e.message));
  }, []);

  const enter = (service: string, usd: number) =>
    api<BalancesView>(`/api/balances/${service}`, json("PUT", { usd })).then(
      (view) => setData(view),
      (e: Error) => setError(e.message),
    );

  return (
    <Panel title="Soldes" level={3} className="balances" aria-label="Soldes">
      {error ? <p className="error small">{error}</p> : null}
      <div className="balance-cards">
        {(data?.balances ?? []).map((balance) => (
          <BalanceCard key={balance.service} balance={balance} rate={data?.usd_to_eur ?? 0.925} onEnter={enter} />
        ))}
      </div>
      {data?.admin_key_set ? (
        <p className="muted small">Clé Admin Claude renseignée : les dépenses réelles remplacent l'estimation locale.</p>
      ) : null}
      <Button busy={busy} onClick={() => refresh()}>
        {busy ? "Lecture…" : "Actualiser"}
      </Button>
    </Panel>
  );
}

function BalanceCard({ balance, rate, onEnter }: { balance: Balance; rate: number; onEnter: (service: string, usd: number) => Promise<unknown> }) {
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const amount = Number(draft.replace(",", "."));
  const valid = draft.trim() !== "" && Number.isFinite(amount) && amount >= 0;
  const source = balance.source === "estimated" ? "estimé" : "réel";
  return (
    <article className={`balance-card ${STATUS_CLASS[balance.status] ?? ""}`} aria-label={balance.label}>
      <h4>
        {balance.label} <Badge>{source}</Badge>
      </h4>
      {balance.status === "ok" && balance.value !== null && balance.value !== undefined ? (
        <>
          <p className="big">
            {balance.unit === "characters"
              ? `${Math.round(balance.value).toLocaleString("fr-FR")} caractères`
              : `${formatUsd(balance.value)} (${formatEur(balance.eur ?? balance.value * rate)})`}
          </p>
          {balance.unit === "characters" && balance.limit ? (
            <>
              <progress
                max={balance.limit}
                value={balance.used ?? 0}
                aria-label={`${(balance.used ?? 0).toLocaleString("fr-FR")} caractères utilisés sur ${balance.limit.toLocaleString("fr-FR")}`}
              />
              <p className="small muted">
                {(balance.used ?? 0).toLocaleString("fr-FR")} utilisés sur {balance.limit.toLocaleString("fr-FR")}
                {balance.reset_at ? `, remise à zéro le ${formatDate(balance.reset_at)}` : ""}
              </p>
            </>
          ) : null}
          {balance.videos_left !== null && balance.videos_left !== undefined ? (
            <p className="small">≈ {balance.videos_left} vidéos restantes</p>
          ) : null}
        </>
      ) : (
        <p className="small">{balance.message}</p>
      )}
      {balance.entered_at ? <p className="small muted">Dernière saisie : {formatDate(balance.entered_at)}.</p> : null}
      {(balance.warnings ?? []).map((warning) => (
        <p key={warning} className="small muted">
          {warning}
        </p>
      ))}
      {balance.can_enter ? (
        <form
          className="balance-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !saving) {
              setSaving(true);
              void onEnter(balance.service, amount).finally(() => setSaving(false));
              setDraft("");
            }
          }}
        >
          <label>
            Solde lu sur la console ($){" "}
            <TextInput inputMode="decimal" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="12,50" />
          </label>
          <Button type="submit" busy={saving} disabled={!valid}>
            Enregistrer
          </Button>{" "}
          {balance.console_url ? (
            <a href={balance.console_url} target="_blank" rel="noreferrer" className="small">
              Ouvrir la console
            </a>
          ) : null}
        </form>
      ) : balance.console_url ? (
        <a href={balance.console_url} target="_blank" rel="noreferrer" className="small">
          Ouvrir la console
        </a>
      ) : null}
    </article>
  );
}
