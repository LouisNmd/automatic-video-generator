import { useEffect, useState, type MutableRefObject } from "react";
import { createPortal } from "react-dom";
import { mediaUrl, type SceneView } from "../../api/client";
import { restoreSheet, saveObjects, saveSheet, type DiagramView, type Sheet, type Thing } from "../../api/diagram";
import { typed, useDraft, useUnsaved } from "../../shared/drafts";
import { Badge } from "../../ui/Badge";
import { Button, LinkButton } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { Select, TextInput } from "../../ui/inputs";
import { DiagramField } from "./DiagramFields";
import { ObjectBoxes, type Boxing } from "./ObjectBoxes";

interface Props {
  run: string;
  scene: SceneView;
  view: DiagramView;
  busy: boolean;
  onView: (view: DiagramView) => void;
  reload: () => void;
  onError: (message: string | null) => void;
  /** The frame of the scene, where the boxes are drawn. */
  host: HTMLElement | null;
  onBoxing: (open: boolean) => void;
  /** Saves what is typed before a preview is asked for; false when refused. */
  beforePreviewRef: MutableRefObject<(() => Promise<boolean>) | null>;
}

const EMPTY: Sheet = {
  figure: "picture", link: "", triggers: [], text: "", date: "", focus: "", title: "", belief: "", verdict: "", kind: "",
  left: { kind: "none", name: "" }, right: { kind: "none", name: "" }, pairs: [], points: [], between: "", value: 0,
  before: "", unit: "", bars: [], together: false, direction: "", source: "", items: [],
};

/** A word of the sentence as it is kept in a sheet: without the punctuation around it. */
const bare = (word: string) => word.replace(/^[\s«»"().,;:!?…]+|[\s«»"().,;:!?…]+$/g, "");

/** « Schéma » of one scene (#516): the figure, its words, the word that triggers it and the object it shows. */
export function DiagramBlock({ run, scene, view, busy, onView, reload, onError, host, onBoxing, beforePreviewRef }: Props) {
  const i = scene.index;
  const data = (view.scenes ?? []).find((s) => s.index === i);
  const saved = JSON.stringify(data?.sheet ?? EMPTY);
  const key = `${run}:${i}:schema`;
  const [draft, setDraft] = useDraft(key, saved);
  const sheet = JSON.parse(draft) as Sheet;
  const dirty = draft !== saved;
  const [boxing, setBoxing] = useState<Boxing | null>(null);
  const [adding, setAdding] = useState<string | null>(null);

  const apply = async (send: () => Promise<DiagramView>) => {
    onError(null);
    try {
      onView(await send());
      reload();
      return true;
    } catch (e) {
      onError((e as Error).message);
      return false;
    }
  };
  const discard = () => {
    typed.delete(key);
    setDraft(saved);
  };
  const save = async () => {
    const ok = await apply(() => saveSheet(run, i, sheet));
    if (ok) typed.delete(key);
    return ok;
  };
  useUnsaved(key, dirty, save, discard);
  useEffect(() => {
    beforePreviewRef.current = async () => (dirty ? save() : true);
    return () => {
      beforePreviewRef.current = null;
    };
  });
  const open = boxing !== null;
  useEffect(() => {
    onBoxing(open);
    return () => onBoxing(false);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!data) return null;
  const figures = view.figures ?? [];
  const figure = figures.find((f) => f.figure === sheet.figure);
  const change = (patch: Partial<Sheet>) => setDraft(JSON.stringify({ ...sheet, ...patch }));
  const wanted = figure?.triggers_by_direction?.[sheet.direction ?? ""] ?? figure?.triggers ?? 1;
  const chosen = sheet.triggers ?? [];
  const pick = (word: string) => {
    if (chosen.includes(word)) return change({ triggers: chosen.filter((w) => w !== word) });
    // Kept in the order of the sentence; one word too many replaces the last one picked.
    const next = [...chosen.slice(0, wanted - 1), word];
    const at = (w: string) => (data.words ?? []).map(bare).indexOf(w);
    change({ triggers: next.sort((a, b) => at(a) - at(b)) });
  };
  const last = i === (view.scenes ?? []).length - 1;
  const objects = data.objects ?? [];
  const previous = data.previous ?? [];
  const box = async (name: string, at: [number, number, number, number]) => {
    const next: Thing[] = [...objects.filter((o) => o.name !== name), { name, box: at, by: "hand" }];
    if (await apply(() => saveObjects(run, i, next, previous.filter((o) => o.name !== name)))) {
      setBoxing({ name: null });
      // The object just drawn is the one of the sheet when the figure shows one and none was chosen.
      if (!sheet.focus && figure?.fields.some((f) => f.name === "focus")) change({ focus: name });
    }
  };
  const origin = data.sheet ? (data.by === "hand" ? "corrigé à la main" : "proposé par Claude") : "pas encore préparé";
  const problems = dirty ? [] : (data.problems ?? []);

  return (
    <section className="diagram-block small" aria-label={`Schéma de la scène ${i + 1}`}>
      <div className="diagram-head">
        <h4>Schéma</h4>
        <Badge tone="neutral">{origin}</Badge>
      </div>
      {(data.outdated ?? []).map((message) => (
        <p key={message} className="warn" role="status">
          ⚠ {message}
        </p>
      ))}
      <fieldset className="diagram-form" disabled={busy}>
        <Field label="Figure" hint={figure?.purpose}>
          <Select value={sheet.figure} onChange={(e) => change({ figure: e.target.value as Sheet["figure"] })}>
            {figures.map((f) => (
              <option key={f.figure} value={f.figure}>
                {f.label}
              </option>
            ))}
          </Select>
        </Field>
        {(figure?.fields ?? []).map((spec) => (
          <div key={`${sheet.figure}-${spec.name}`}>
            <DiagramField spec={spec} sheet={sheet} scene={data} view={view} change={change} />
          </div>
        ))}
        <div className="actions">
          <Button size="small" aria-pressed={boxing?.name === null} onClick={() => setBoxing({ name: null })}>
            Montrer les objets sur l'image
          </Button>
          <Button size="small" onClick={() => setAdding("")}>
            Ajouter un objet
          </Button>
          {objects.some((o) => o.name === sheet.focus) ? (
            <Button size="small" onClick={() => setBoxing({ name: sheet.focus ?? null })}>
              Corriger le cadre de « {sheet.focus} »
            </Button>
          ) : null}
        </div>
        {adding !== null ? (
          <div className="actions">
            <TextInput aria-label="Nom du nouvel objet" placeholder="nom de l'objet" value={adding} onChange={(e) => setAdding(e.target.value)} />
            <Button
              size="small"
              disabled={!adding.trim() || !scene.image}
              onClick={() => {
                setBoxing({ name: adding.trim().toLocaleLowerCase("fr") });
                setAdding(null);
              }}
            >
              Placer son cadre
            </Button>
          </div>
        ) : null}
        {previous.map((o) => (
          <p key={o.name} className="warn">
            ⚠ Le cadre de « {o.name} » a été placé sur l'ancienne image.{" "}
            <LinkButton onClick={() => apply(() => saveObjects(run, i, [...objects.filter((x) => x.name !== o.name), o], previous.filter((x) => x.name !== o.name)))}>
              Garder « {o.name} »
            </LinkButton>{" "}
            <LinkButton onClick={() => apply(() => saveObjects(run, i, objects, previous.filter((x) => x.name !== o.name)))}>
              Oublier « {o.name} »
            </LinkButton>
          </p>
        ))}
        {sheet.figure !== "picture" ? (
          <fieldset className="diagram-words">
            <legend>Apparaît sur {wanted > 1 ? "(deux mots)" : "(un mot)"}</legend>
            <p>
              {(data.words ?? []).map((word, at) => (
                <Button
                  key={at}
                  size="small"
                  className="diagram-word"
                  aria-pressed={chosen.includes(bare(word))}
                  onClick={() => pick(bare(word))}
                >
                  {word}
                </Button>
              ))}
            </p>
            <p className="muted">{chosen.length ? `Mot choisi : ${chosen.join(", ")}` : "Aucun mot choisi : cliquez un mot."}</p>
          </fieldset>
        ) : null}
        {last ? null : (
          <Field label="Puis" hint={`Mot écrit sur la flèche vers la scène ${i + 2}`}>
            <Select value={sheet.link ?? ""} onChange={(e) => change({ link: e.target.value as Sheet["link"] })}>
              {(view.links ?? []).map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </fieldset>
      {problems.length ? (
        <div className="warn" role="alert">
          <p>Cette scène sera montrée sans schéma tant que ces points ne sont pas corrigés :</p>
          <ul>
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="actions">
        <Button size="small" variant="primary" disabled={busy || !dirty} onClick={() => save()}>
          Enregistrer le schéma
        </Button>
        {dirty ? (
          <>
            <Button size="small" onClick={discard}>
              Annuler
            </Button>
            <span className="muted">Modifications non enregistrées.</span>
          </>
        ) : null}
        {data.revertible ? (
          <LinkButton
            disabled={busy}
            onClick={async () => {
              if (await apply(() => restoreSheet(run, i))) typed.delete(key);
            }}
          >
            Revenir à la proposition
          </LinkButton>
        ) : null}
      </div>
      {boxing && host && scene.image
        ? createPortal(
            <ObjectBoxes
              key={boxing.name ?? ""}
              number={i + 1}
              url={mediaUrl(run, scene.image)}
              objects={objects}
              boxing={boxing}
              onBox={box}
              onDone={() => setBoxing(null)}
            />,
            host,
          )
        : null}
    </section>
  );
}
