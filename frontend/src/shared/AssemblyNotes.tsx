import { Fragment } from "react";
import type { RunDetail } from "../api/client";
import { LinkButton } from "../ui/Button";
import { Notice } from "../ui/Notice";

type Readiness = NonNullable<RunDetail["readiness"]>;

/** What the assembly would show without being up to date, said before it starts (#481): no confirmation window. */
const NOTES: [keyof Readiness & string, string][] = [
  ["outdated_images", "l'image ne correspond plus au texte ou au plan : elle sera montée telle quelle."],
  ["missing_clips", "« Clip IA » est choisi sans clip : la scène sera montée avec son image."],
  ["pending_clips", "le clip est en cours de fabrication : assembler maintenant montre l'image."],
];

export function AssemblyNotes({ readiness, onOpenScene }: { readiness?: Readiness | null; onOpenScene: (index: number) => void }) {
  const notes = NOTES.filter(([key]) => (readiness?.[key] ?? []).length > 0);
  if (!readiness || notes.length === 0) return null;
  return (
    <Notice tone="attention" className="small">
      {notes.map(([key, text]) => {
        const scenes = readiness[key] ?? [];
        return (
          <div key={key}>
            {scenes.length > 1 ? "Scènes " : "Scène "}
            {scenes.map((index, at) => (
              <Fragment key={index}>
                {at > 0 ? (at === scenes.length - 1 ? " et " : ", ") : ""}
                <LinkButton className="small" aria-label={`Ouvrir la scène ${index + 1}`} onClick={() => onOpenScene(index)}>
                  {index + 1}
                </LinkButton>
              </Fragment>
            ))}
            {" : "}
            {text}
          </div>
        );
      })}
    </Notice>
  );
}
