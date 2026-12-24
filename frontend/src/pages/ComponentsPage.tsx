import { Spinner } from "../ui/Spinner";
import { useState } from "react";
import { Badge } from "../ui/Badge";
import { Button, LinkButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Disclosure } from "../ui/Disclosure";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Checkbox, FileButton, NumberInput, Radio, Select, TextInput } from "../ui/inputs";
import { Notice } from "../ui/Notice";
import { Panel } from "../ui/Panel";
import { Slider } from "../ui/Slider";
import { TextArea } from "../ui/TextArea";
import { Tile } from "../ui/Tile";

const TOKENS = ["bg", "panel", "side", "line", "line-strong", "field", "field-line", "text", "muted", "accent", "accent-text", "accent-soft", "ok", "ok-soft", "warn", "warn-soft", "err"];
const TONES = [
  ["neutral", "Neutre"],
  ["ok", "Validée"],
  ["attention", "À revoir"],
  ["error", "En échec"],
] as const;
/** A plain grey 9:16 picture: the page needs no file. */
const PICTURE = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='90' height='160'%3E%3Crect width='90' height='160' fill='gray'/%3E%3C/svg%3E";

/**
 * « #/composants » (#411): every shared component in every state, for who writes the screens (no link in the app).
 * The rules are in docs/charte-graphique.md.
 */
export function ComponentsPage() {
  const [chosen, setChosen] = useState(1);
  const [open, setOpen] = useState(false);
  const [level, setLevel] = useState(100);
  return (
    <>
      <h2>Composants</h2>
      <Panel title="Couleurs">
        <div className="components-row">
          {TOKENS.map((name) => (
            <span key={name} className="swatch">
              <i style={{ background: `var(--${name})` }} />
              --{name}
            </span>
          ))}
        </div>
      </Panel>
      <Panel title="Boutons" aside={<Badge tone="ok">Validée</Badge>}>
        {(["primary", "default", "quiet", "danger"] as const).map((variant) => (
          <div key={variant} className="components-row">
            <Button variant={variant}>{variant}</Button>
            <Button variant={variant} size="small">
              {variant} small
            </Button>
            <Button variant={variant} busy>
              En cours
            </Button>
            <Button variant={variant} size="small" busy>
              En cours, petit
            </Button>
            <Button variant={variant} disabled>
              Désactivé
            </Button>
          </div>
        ))}
        <div className="components-row">
          <LinkButton>Action en texte</LinkButton>
          <LinkButton disabled>Désactivée</LinkButton>
          <span>
            <LinkButton className="busy">En cours</LinkButton>, puis la suite du texte
          </span>
          <FileButton onFiles={() => {}}>Choisir un fichier…</FileButton>
        </div>
      </Panel>
      <Panel title="Champs">
        <Field label="Texte" hint="Aide sous le titre.">
          <TextInput placeholder="Texte indicatif" />
        </Field>
        <Field label="En erreur" error="Ce champ est obligatoire.">
          <TextInput />
        </Field>
        <Field label="Désactivé">
          <TextInput disabled value="Non modifiable" readOnly />
        </Field>
        <Field label="Nombre">
          <NumberInput defaultValue={4} />
        </Field>
        <Field label="Liste">
          <Select defaultValue="b">
            <option value="a">Première</option>
            <option value="b">Deuxième</option>
          </Select>
        </Field>
        <Field label="Texte long" counter="0 / 300">
          <TextArea maxLength={300} />
        </Field>
        <div className="components-row">
          <Checkbox label="Cochée" defaultChecked />
          <Checkbox label="Décochée" />
          <Checkbox label="Désactivée" disabled />
          <Radio name="demo" label="Choix 1" defaultChecked />
          <Radio name="demo" label="Choix 2" />
          <Radio name="demo" label="Désactivé" disabled />
        </div>
        <Slider label="Intensité" value={level} min={50} max={150} step={5} ticks={["discret", "normal", "marqué"]} describe={(v) => `${v} %`} format={(v) => `${v} %`} onCommit={setLevel} />
        <Slider label="Désactivé" value={75} min={50} max={150} step={5} ticks={["discret", "normal", "marqué"]} describe={(v) => `${v} %`} format={(v) => `${v} %`} disabled onCommit={() => {}} />
      </Panel>
      <Panel title="Badges et messages">
        <div className="components-row">
          {TONES.map(([tone, text]) => (
            <Badge key={tone} tone={tone}>
              {text}
            </Badge>
          ))}
          <Badge tone="ok" solid>
            Sur une image
          </Badge>
        </div>
        {TONES.map(([tone, text]) => (
          <Notice key={tone} tone={tone}>
            Message : {text.toLowerCase()}.
          </Notice>
        ))}
      </Panel>
      <Panel title="Repli, vignettes et vide">
        <Disclosure title="Détails">
          <p>Ce qui ne sert pas au premier regard.</p>
        </Disclosure>
        <div className="components-row">
          {[1, 2, 3].map((n) => (
            <Tile key={n} selected={chosen === n} disabled={n === 3} onClick={() => setChosen(n)}>
              <img src={PICTURE} alt="" width={90} height={160} />
              Version {n}
            </Tile>
          ))}
        </div>
        <EmptyState title="Aucune vidéo" action={<Button variant="primary">Nouvelle vidéo</Button>}>
          <p>Les vidéos créées apparaîtront ici.</p>
        </EmptyState>
      </Panel>
      <Panel title="Attente">
        <p>Un clic qui attend une réponse le montre.</p>
        <div className="actions">
          <Button onClick={() => new Promise((resolve) => window.setTimeout(resolve, 2000))}>Attendre 2 secondes</Button>
          <Spinner>Chargement…</Spinner>
        </div>
      </Panel>
      <Panel title="Fenêtre">
        <Button onClick={() => setOpen(true)}>Ouvrir une fenêtre</Button>
        {open ? (
          <Dialog label="Exemple de fenêtre" onClose={() => setOpen(false)}>
            <h3>Exemple de fenêtre</h3>
            <p>Échap la ferme ; le focus revient au bouton.</p>
            <div className="actions end">
              <Button onClick={() => setOpen(false)}>Annuler</Button>
              <Button variant="primary" autoFocus onClick={() => setOpen(false)}>
                Confirmer
              </Button>
            </div>
          </Dialog>
        ) : null}
      </Panel>
    </>
  );
}
