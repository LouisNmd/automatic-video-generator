import { Spinner } from "../../ui/Spinner";
import { useCallback, useEffect, useState } from "react";
import { formatUsd } from "../../format";
import {
  ApiError,
  type HookChoiceResult,
  type HookFinalist,
  type HookPreview,
  type HookView,
  type JobView,
} from "../../api/client";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { useUnsaved } from "../../shared/drafts";
import { HOOK_FAMILY_LABELS } from "../../labels";
import { Field } from "../../ui/Field";
import { Button } from "../../ui/Button";
import { Radio, TextInput } from "../../ui/inputs";
import { Disclosure } from "../../ui/Disclosure";
import { Badge } from "../../ui/Badge";
import { chooseHook, getHook, previewHook, reverifyHook, revertHook } from "../../api/hook";

interface Props {
  run: string;
  /** Another task is running on this run: nothing can be chosen. */
  busy: boolean;
  /** Changes whenever the run changes (a finished task, a save): the panel reads the API again. */
  version: string | number | undefined;
  /** Asked before saving (the page warns when stages after this one are validated); false cancels. */
  beforeSave: () => Promise<boolean>;
  /** After a choice, a revert or the start of a task: the page reloads the run. */
  changed: (job?: JobView) => void;
  /** Starts the search for hooks (paid: the page asks for the confirmation). */
  search: () => void;
  /** The hook search is running. */
  searching?: boolean;
  /** Validates the stage keeping a claim the check did not confirm (the person's explicit decision). */
  keep: () => void;
}

type Pick = { kind: "finalist" | "current"; id: number | null };

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** One card: the sentence, the first image, the plan type, the noise, the question, the scene that answers. */
function Card({
  card,
  picked,
  old,
  onPick,
}: {
  card: HookFinalist;
  picked: boolean;
  old: boolean;
  onPick: () => void;
}) {
  const entry = card.entry;
  return (
    <li className={`hook-card${picked ? " picked" : ""}`}>
      <label>
        <Radio name="hook-pick" checked={picked} onChange={onPick} />{" "}
        {old ? <Badge>Accroche actuelle</Badge> : <Badge>{HOOK_FAMILY_LABELS[entry.family] ?? entry.family}</Badge>}
        <strong className="hook-sentence">{entry.text}</strong>
      </label>
      <dl className="small">
        <dt>Première image</dt>
        <dd>{entry.image_fr || `${entry.shot.frame} (description en anglais)`}</dd>
        {card.recipe_label ? (
          <>
            <dt>Plan type</dt>
            <dd>{card.recipe_label}</dd>
          </>
        ) : null}
        {entry.sound_fr || entry.sound ? (
          <>
            <dt>Bruit prévu</dt>
            <dd>{entry.sound_fr || entry.sound}</dd>
          </>
        ) : null}
        {entry.script_evidence ? (
          <>
            <dt>Dans le script (scène {entry.script_evidence.scene + 1})</dt>
            <dd>« {entry.script_evidence.passage} »</dd>
          </>
        ) : null}
        {entry.open_question ? (
          <>
            <dt>Question du spectateur</dt>
            <dd>{entry.open_question}</dd>
            <dt>La scène qui y répond</dt>
            <dd>scène {entry.answered_in_scene + 1}</dd>
          </>
        ) : null}
        <dt>Retouches demandées au script</dt>
        <dd>
          {card.edit_count === 0
            ? "aucune"
            : `${card.edit_count}${card.essential_count ? ` dont ${card.essential_count} indispensable${card.essential_count > 1 ? "s" : ""}` : ""}`}
        </dd>
      </dl>
    </li>
  );
}

/**
 * The « Accroche » stage: choose among the finalists on text, accept the edits of the other scenes one by one, check the
 * facts of the scenes that changed. The server computes everything (words, duration, cost, statuses): nothing here does.
 */
export function HookPanel({ run, busy, version, beforeSave, changed, search, searching, keep }: Props) {
  const ask = useConfirm();
  const [view, setView] = useState<HookView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [text, setText] = useState("");
  const [accepted, setAccepted] = useState<number[]>([]);
  const [preview, setPreview] = useState<HookPreview | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [result, setResult] = useState<HookChoiceResult | null>(null);
  const [working, setWorking] = useState(false);
  

  const load = useCallback(
    () =>
      getHook(run).then(
        (v) => {
          setView(v);
          setError(null);
        },
        (e: Error) => setError(e.message),
      ),
    [run],
  );
  useEffect(() => {
    void load();
  }, [load, version]);

  const cards = view ? [...(view.current_card ? [view.current_card] : []), ...(view.finalists ?? [])] : [];
  const picked = pick?.kind === "finalist" ? (cards.find((c) => c.entry.id === pick.id) ?? null) : null;
  const original = picked ? picked.entry.text : "";
  const edited = picked !== null && text.trim() !== original.trim();

  const choose = (next: Pick) => {
    setPick(next);
    setResult(null);
    const card = next.kind === "finalist" ? cards.find((c) => c.entry.id === next.id) : undefined;
    setText(card ? card.entry.text : "");
    // Every edit starts accepted: the person refuses the ones they do not want, one by one.
    setAccepted(card ? (card.edits ?? []).map((e) => e.index) : []);
  };

  const body = pick
    ? {
        kind: pick.kind === "current" ? "current" : edited ? "edited" : "finalist",
        entry_id: pick.kind === "current" ? null : pick.id,
        text: edited ? text : null,
        accepted_edits: accepted,
      }
    : null;
  const bodyKey = JSON.stringify(body);

  useEffect(() => {
    // The words, the estimated duration and the refusals come from the engine, read again at each change.
    if (!body) return;
    let current = true;
    previewHook(run, body).then(
      (p) => {
        if (!current) return;
        setPreview(p);
        setRefusal(null);
      },
      (e: Error) => {
        if (!current) return;
        setPreview(null);
        setRefusal(e.message);
      },
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, bodyKey]);

  const toggle = (index: number, on: boolean) =>
    setAccepted(on ? [...new Set([...accepted, index])].sort() : accepted.filter((i) => i !== index));

  const confirmChoice = async () => {
    if (!body || !(await beforeSave())) return false;
    setWorking(true);
    setError(null);
    try {
      setResult(await chooseHook(run, body));
      await load();
      changed();
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    } finally {
      setWorking(false);
    }
  };
  // A sentence chosen or typed and not confirmed yet is lost when the stage is left.
  useUnsaved("hook", pick !== null && result === null, confirmChoice, () => setPick(null));

  const recheck = async (title = "Revérifier les scènes modifiées par l'accroche") => {
    setError(null);
    try {
      const job = await withConfirmation(ask, title, (confirmed) =>
        reverifyHook(run, { confirmed }),
      );
      if (job) changed(job);
    } catch (e) {
      setError(message(e));
    }
  };

  const revert = async () => {
    setError(null);
    try {
      setView(await revertHook(run));
      setResult(null);
      setPick(null);
      changed();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : message(e));
    }
  };

  if (!view) return error ? <p className="error small">{error}</p> : <p className="small muted"><Spinner>Chargement…</Spinner></p>;
  if (!view.enabled)
    return (
      <p className="small muted">
        La recherche d'accroche est désactivée (réglage « Accroche » des réglages). Cette étape ne change rien : la vidéo garde son
        accroche actuelle.
      </p>
    );

  const choice = view.choice;
  const check = view.reverification;
  return (
    <div className="hook-panel">
      <p>
        Accroche actuelle : <strong>« {view.current} »</strong>
      </p>
      {view.rest ? <p className="small muted hook-rest">Suite de la scène 1 : « {view.rest} »</p> : null}
      {error ? <p className="error small">{error}</p> : null}
      {!view.found ? (
        <>
          {view.unreadable ? (
            <p className="warn small" role="alert">
              La dernière recherche est illisible. Le fichier hook.json est conservé.
            </p>
          ) : (
            <p className="small muted">
              Aucune recherche faite pour cette vidéo. La recherche écrit des accroches à partir des affirmations confirmées,
              les fait lire comme par un spectateur, puis vous en présente trois. Vous pouvez aussi garder l'accroche actuelle.
            </p>
          )}
          <div className="actions">
            <Button busy={searching} disabled={busy} onClick={search}>
              Chercher des accroches
            </Button>
            <Button disabled={busy || working} onClick={() => chooseHook(run, { kind: "current" }).then(() => { void load(); changed(); }, (e: Error) => setError(e.message))}>
              Garder l'accroche actuelle
            </Button>
          </div>
        </>
      ) : (
        <>
          {view.weak_subject ? (
            <p className="warn small" role="status">
              Sujet sans accroche forte : {view.reason} Vous pouvez quand même valider l'étape avec l'accroche actuelle.
            </p>
          ) : null}
          {(view.warnings ?? []).map((w) => (
            <p key={w} className="small warn">
              {w}
            </p>
          ))}
          <fieldset className="hook-cards" disabled={busy || working}>
            <legend>Choisir l'accroche</legend>
            {cards.length === 0 ? (
              <p className="small muted">
                Aucune finaliste. Proposez d'autres accroches, ou gardez l'accroche actuelle.
              </p>
            ) : null}
            <ul className="plain">
              {cards.map((card) => (
                <Card
                  key={card.entry.id}
                  card={card}
                  old={card.entry.source === "current"}
                  picked={pick?.kind === "finalist" && pick.id === card.entry.id}
                  onPick={() => choose({ kind: "finalist", id: card.entry.id })}
                />
              ))}
              <li className="hook-card">
                <label>
                  <Radio name="hook-pick" checked={pick?.kind === "current"} onChange={() => choose({ kind: "current", id: null })} />{" "}
                  <strong>Garder l'accroche actuelle</strong> : « {view.current} »
                </label>
              </li>
            </ul>
          </fieldset>

          {picked ? (
            <section className="hook-edit" aria-label="Retouches et phrase">
              <Field label="Phrase d'accroche">
                <TextInput value={text} onChange={(e) => setText(e.target.value)} aria-describedby="hook-count" />
              </Field>
              {preview ? (
                <p id="hook-count" className={`small ${preview.words > preview.max_words ? "warn" : "muted"}`}>
                  {preview.words} mot{preview.words > 1 ? "s" : ""} ({preview.max_words} au plus) · durée estimée de la vidéo :{" "}
                  {preview.check.duration ? `${Math.round(preview.check.duration)} s` : "inconnue"}
                  {preview.check.duration_off ? ` (${preview.check.duration_off === "too_long" ? "trop longue" : "trop courte"})` : ""}
                </p>
              ) : null}
              {(picked.edits ?? []).length ? <h4>Retouches des autres scènes</h4> : <p className="small muted">Aucune retouche demandée.</p>}
              <ul className="plain">
                {(picked.edits ?? []).map((edit) => (
                  <li key={edit.index} className="hook-diff">
                    <p className="small">
                      <strong>Scène {edit.scene + 1}</strong>
                      {edit.essential ? <Badge tone="attention"> Indispensable</Badge> : <Badge> Facultative</Badge>}
                      {!edit.applicable ? <Badge tone="error"> Ne s'applique plus</Badge> : null}
                    </p>
                    <div className="diff">
                      <div>
                        <p className="small muted">Avant</p>
                        <p>{edit.scene_text}</p>
                      </div>
                      <div>
                        <p className="small muted">Après</p>
                        <p>{edit.new_scene_text || edit.after}</p>
                      </div>
                    </div>
                    <div className="row" role="group" aria-label={`Retouche de la scène ${edit.scene + 1}`}>
                      <Button aria-pressed={accepted.includes(edit.index)} onClick={() => toggle(edit.index, true)}>
                        Accepter
                      </Button>
                      <Button aria-pressed={!accepted.includes(edit.index)} onClick={() => toggle(edit.index, false)}>
                        Refuser
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {refusal && pick ? (
            <p className="error small" role="alert">
              {refusal}
            </p>
          ) : null}
          {preview && (preview.warnings ?? []).length ? (
            <ul className="small warn">
              {(preview.warnings ?? []).map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : null}
          <div className="actions">
            <Button disabled={!pick || !!refusal || busy || working} onClick={() => confirmChoice()}>
              {pick?.kind === "current" ? "Garder l'accroche actuelle" : "Choisir cette accroche"}
            </Button>
            <Button busy={searching} disabled={busy} onClick={search}>
              Proposer d'autres accroches
            </Button>
          </div>
        </>
      )}

      {choice ? (
        <section className="hook-state" aria-label="Accroche choisie" role="status">
          <p>
            Accroche choisie : <strong>« {choice.text} »</strong>
            {choice.kept_current ? " (l'accroche actuelle)" : ""}
          </p>
          {result?.voice_warning ? <p className="small warn">{result.voice_warning}</p> : null}
          {(choice.warnings ?? []).map((w) => (
            <p key={w} className="small warn">
              {w}
            </p>
          ))}
          {check.status === "pending" ? (
            <>
              <p className="small warn">
                Les scènes {(check.scenes ?? []).map((i) => i + 1).join(", ")} ont changé : leurs faits sont à revérifier avant de valider.
              </p>
              <Button disabled={busy} onClick={() => recheck()}>
                Revérifier les scènes modifiées ({(check.scenes ?? []).length})
              </Button>
            </>
          ) : null}
          {check.status === "ok" ? <p className="small">Faits déjà vérifiés : rien à relancer.</p> : null}
          {check.status === "own_words" ? (
            <>
              <p className="small">Votre phrase est gardée sans vérification (« non vérifiée ») : rien à relancer.</p>
              {view.check_usd != null ? (
                <Button disabled={busy} onClick={() => recheck("Vérifier cette phrase")}>
                  Vérifier cette phrase · ~{formatUsd(view.check_usd)}
                </Button>
              ) : null}
            </>
          ) : null}
          {check.status === "contested" ? (
            <div role="alert">
              <p className="error small">Une affirmation n'est pas confirmée :</p>
              <ul className="small">
                {(check.problems ?? []).map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
              <div className="actions">
                <Button disabled={busy} onClick={keep}>
                  Maintenir le texte
                </Button>
              </div>
            </div>
          ) : null}
          {view.can_revert ? (
            <Button disabled={busy} onClick={() => revert()}>
              Revenir au texte d'avant
            </Button>
          ) : null}
        </section>
      ) : null}

      {(view.others ?? []).length ? (
        <Disclosure title={<>Candidates écartées ({(view.others ?? []).length})</>} summaryProps={{ "className": "small" }}>
          <ul className="plain small">
            {(view.others ?? []).map((o) => (
              <li key={o.id}>
                « {o.text} » : {o.status === "refused" ? (o.reasons ?? []).join(" ; ") : "gardée, mais pas parmi les trois meilleures"}
              </li>
            ))}
          </ul>
        </Disclosure>
      ) : null}
      {(view.previous ?? []).length ? (
        <Disclosure title={<>Finalistes des recherches précédentes ({(view.previous ?? []).length})</>} summaryProps={{ "className": "small" }}>
          {(view.previous ?? []).map((group, n) => (
            <ul key={n} className="plain small">
              {group.map((o) => (
                <li key={o.id}>
                  « {o.text} » ({HOOK_FAMILY_LABELS[o.family] ?? o.family})
                </li>
              ))}
            </ul>
          ))}
        </Disclosure>
      ) : null}
    </div>
  );
}
