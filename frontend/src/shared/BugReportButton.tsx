import { useCallback, useEffect, useRef, useState } from "react";
import { api, json } from "../api/client";
import type { components } from "../api/schema";
import { copyText } from "../features/publish/PublishKit";
import { Field } from "../ui/Field";
import { TextArea } from "../ui/TextArea";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";

type Report = components["schemas"]["BugReportView"];

/** Wait after the last key before the report is written again with the note. */
const DELAY = 500;

/**
 * « Signaler un bug » (#264): the server writes the report (no key, no path), this shows it and copies it.
 * ``run`` = the video shown; without it, the report of the app alone.
 */
export function BugReportButton({ run, scene }: { run?: string; scene?: number | null }) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => {
    setOpen(false);
    opener.current?.focus();
  }, []);
  return (
    <>
      <Button size="small" ref={opener} onClick={() => setOpen(true)}>
        Signaler un bug
      </Button>
      {open ? <BugDialog run={run} scene={scene ?? null} close={close} /> : null}
    </>
  );
}

function BugDialog({ run, scene, close }: { run?: string; scene: number | null; close: () => void }) {
  const [note, setNote] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const first = useRef(true);
  const url = run ? `/api/runs/${run}/bug-report` : "/api/bug-report";

  useEffect(() => {
    let current = true;
    const timer = window.setTimeout(
      () => {
        api<Report>(url, json("POST", run ? { note, scene } : { note })).then(
          (r) => current && (setReport(r), setMessage(null)),
          (e: Error) => current && setMessage(e.message),
        );
      },
      first.current ? 0 : DELAY,
    );
    first.current = false;
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [url, run, scene, note]);

  const copy = async () => {
    if (report) setMessage((await copyText(report.text)) ? "Copié" : "La copie a échoué : sélectionnez le texte et copiez-le.");
  };

  return (
    <Dialog label="Signaler un bug" className="bug-report" onClose={close}>
        <h3>Signaler un bug</h3>
        <Field label="Ce que vous avez observé (facultatif)">
          <TextArea autoFocus maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <Field label="Aperçu du rapport">
          <TextArea className="code" maxRows={14} readOnly value={report?.text ?? "Préparation…"} />
        </Field>
        {report ? (
          <p className="small muted">
            {report.size} caractères.{report.omitted.length ? ` Omis : ${report.omitted.join(" ; ")}.` : ""}
          </p>
        ) : null}
        <p className="small">
          Ce rapport ne contient ni clé ni chemin de votre Mac. Relisez-le avant de le publier : le dépôt GitHub est
          public.
        </p>
        <p className="small" role="status">
          {message}
        </p>
        <div className="actions">
          <Button onClick={close}>
            Fermer
          </Button>
          <Button variant="primary" disabled={!report} onClick={() => copy()}>
            Copier
          </Button>
        </div>
    </Dialog>
  );
}
