import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Badge } from "./Badge";
import { Button, LinkButton } from "./Button";
import { Dialog } from "./Dialog";
import { Disclosure } from "./Disclosure";
import { EmptyState } from "./EmptyState";
import { Field } from "./Field";
import { Checkbox, FileButton, NumberInput, Radio, Select, TextInput } from "./inputs";
import { Notice } from "./Notice";
import { Panel } from "./Panel";
import { Slider } from "./Slider";
import { TextArea } from "./TextArea";
import { Tile } from "./Tile";

describe("composants partagés", () => {
  it("Button : type button, désactivé et occupé ne se pressent pas", () => {
    const click = vi.fn();
    render(
      <>
        <Button variant="primary" onClick={click}>
          Valider
        </Button>
        <Button busy onClick={click}>
          Envoi
        </Button>
        <Button disabled onClick={click}>
          Non
        </Button>
        <LinkButton onClick={click}>Voir</LinkButton>
      </>,
    );
    expect(screen.getByRole("button", { name: "Valider" }).getAttribute("type")).toBe("button");
    expect(screen.getByRole("button", { name: "Envoi" }).getAttribute("aria-disabled")).toBe("true");
    for (const name of ["Envoi", "Non", "Valider", "Voir"]) fireEvent.click(screen.getByRole("button", { name }));
    expect(click).toHaveBeenCalledTimes(2);
  });

  it("les champs gardent leur nom, leur aide et leur erreur dans Field", () => {
    render(
      <>
        <Field label="Titre" hint="Court." error="Obligatoire.">
          <TextInput />
        </Field>
        <Field label="Nombre">
          <NumberInput />
        </Field>
        <Field label="Liste">
          <Select>
            <option>a</option>
          </Select>
        </Field>
        <Field label="Long">
          <TextArea />
        </Field>
        <Field label="Fichier">
          <FileButton onFiles={() => {}}>Choisir</FileButton>
        </Field>
        <Checkbox label="Coché" defaultChecked />
        <Radio label="Choix" disabled />
      </>,
    );
    const title = screen.getByRole("textbox", { name: "Titre" });
    expect(title.getAttribute("aria-invalid")).toBe("true");
    expect(title.getAttribute("aria-describedby")).toContain("-error");
    expect(screen.getByRole("spinbutton", { name: "Nombre" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Liste" })).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "Long" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Fichier" })).toBeTruthy();
    expect((screen.getByRole("checkbox", { name: "Coché" }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole("radio", { name: "Choix" }) as HTMLInputElement).disabled).toBe(true);
  });

  it("FileButton donne les fichiers choisis", () => {
    const got = vi.fn();
    const { container } = render(<FileButton onFiles={got}>Choisir</FileButton>);
    const file = new File(["x"], "a.png");
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [file] } });
    expect(got).toHaveBeenCalledWith([file]);
  });

  it("Slider : nom accessible, enregistré au relâchement", () => {
    const commit = vi.fn();
    render(<Slider label="Force" value={100} min={50} max={150} step={5} ticks={["a", "b", "c"]} describe={(v) => `${v} %`} format={String} onCommit={commit} />);
    const slider = screen.getByRole("slider", { name: "Force" });
    fireEvent.change(slider, { target: { value: "120" } });
    expect(commit).not.toHaveBeenCalled();
    fireEvent.keyUp(slider, { key: "ArrowRight" });
    expect(commit).toHaveBeenCalledWith(120);
  });

  it("Panel, Disclosure et EmptyState ont un titre lisible", () => {
    render(
      <>
        <Panel title="Image" aside={<Badge tone="ok">Validée</Badge>}>
          contenu
        </Panel>
        <Disclosure title="Détails">dedans</Disclosure>
        <EmptyState title="Rien ici" action={<Button>Créer</Button>} />
      </>,
    );
    expect(screen.getByRole("region", { name: "Image" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Image" })).toBeTruthy();
    expect(screen.getByText("Détails").tagName).toBe("SUMMARY");
    expect(screen.getByText("Rien ici")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Créer" })).toBeTruthy();
  });

  it("Badge et Notice disent leur état par une forme, l'erreur est annoncée", () => {
    render(
      <>
        <Badge tone="attention">À revoir</Badge>
        <Notice tone="error">Raté.</Notice>
        <Notice tone="ok">Fait.</Notice>
      </>,
    );
    expect(screen.getByText("À revoir").textContent).toContain("⚠");
    expect(screen.getByRole("alert").textContent).toContain("✕");
    expect(screen.getByRole("status").textContent).toContain("✓");
  });

  it("Tile dit si elle est choisie", () => {
    render(<Tile selected>Version 1</Tile>);
    expect(screen.getByRole("button", { name: "Version 1" }).getAttribute("aria-pressed")).toBe("true");
  });

  function Opener() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <Button onClick={() => setOpen(true)}>Ouvrir</Button>
        {open ? (
          <Dialog label="Fenêtre" onClose={() => setOpen(false)}>
            <Button>Un</Button>
            <Button autoFocus>Deux</Button>
          </Dialog>
        ) : null}
      </>
    );
  }

  it("Dialog : focus dedans, Tab reste, Échap ferme et le focus revient", () => {
    render(<Opener />);
    const opener = screen.getByRole("button", { name: "Ouvrir" });
    opener.focus();
    fireEvent.click(opener);
    const [one, two] = ["Un", "Deux"].map((name) => screen.getByRole("button", { name }));
    expect(document.activeElement).toBe(two);
    fireEvent.keyDown(two, { key: "Tab" });
    expect(document.activeElement).toBe(one);
    fireEvent.keyDown(one, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(two);
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Fenêtre" }), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});
