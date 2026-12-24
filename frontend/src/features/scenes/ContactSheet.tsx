import type { ReactNode } from "react";
import { mediaUrl, type CastView, type SceneView } from "../../api/client";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/inputs";

interface Props {
  run: string;
  filterChoices: [string, string, number][];
  filter: string;
  setFilter: (id: string) => void;
  castChoices: { id: string; name: string; n: number }[];
  character: string;
  setCharacter: (id: string) => void;
  /** The character the sheet is filtered by. */
  reference: CastView | undefined;
  shownScenes: SceneView[];
  tile: (scene: SceneView) => ReactNode;
}

/** All the images at once (#235), filtered by state or by character; nothing is validated here. */
export function ContactSheet({
  run,
  filterChoices,
  filter,
  setFilter,
  castChoices,
  character,
  setCharacter,
  reference,
  shownScenes,
  tile,
}: Props) {
  return (
    <section className="contact-sheet" aria-label="Planche des scènes">
      <div className="actions sheet-filters" role="group" aria-label="Filtres de la planche">
        {filterChoices.map(([id, label, n]) => (
          <Button
            key={id} size="small"
            aria-pressed={filter === id}
            onClick={() => setFilter(id)}
          >
            {label} ({n})
          </Button>
        ))}
        {castChoices.length > 0 ? (
          <label className="small">
            Personnage{" "}
            <Select
              aria-label="Filtrer par personnage"
              value={character}
              onChange={(e) => setCharacter(e.target.value)}
            >
              <option value="">Tous les personnages</option>
              {castChoices.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.n})
                </option>
              ))}
            </Select>
          </label>
        ) : null}
      </div>
      {reference?.image ? (
        <p className="small reference">
          <img
            src={mediaUrl(run, reference.image)}
            alt={`Référence de ${reference.name}`}
            className="reference-image"
          />{" "}
          Référence de {reference.name} : les {shownScenes.length} scènes où il apparaît
        </p>
      ) : null}
      <ol className="sheet-grid" aria-label="Images des scènes">
        {shownScenes.map((s) => (
          <li key={s.index}>{tile(s)}</li>
        ))}
      </ol>
      {shownScenes.length === 0 ? <p className="small muted">Aucune scène ne correspond à ce filtre.</p> : null}
    </section>
  );
}
