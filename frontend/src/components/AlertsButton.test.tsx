import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AlertsButton, type Alert } from "./AlertsButton";

const alerts: Alert[] = [
  { stage: "voice", rule: "R7", message: "groupe « trop long » : 45 caractères par seconde", scene: 2, level: "watch", url: "https://example.org/sources" },
  { stage: "assemble", rule: "R15", message: "flashs limités à 3 par seconde", level: "watch", url: "https://example.org/sources" },
  { stage: "voice", rule: "", message: "Voix de secours edge-tts", level: "watch", url: "" },
];
const label = (stage: string) => ({ voice: "Voix", assemble: "Assemblage" })[stage] ?? stage;

const show = (onOpen = vi.fn(), list = alerts, blocking = 0) =>
  render(<AlertsButton alerts={list} blocking={blocking} stageLabel={label} onOpen={onOpen} />);

describe("le bouton des alertes", () => {
  it("n'affiche rien quand il n'y a rien à regarder ni à corriger", () => {
    const { container } = show(vi.fn(), [], 0);
    expect(container.firstChild).toBeNull();
  });

  it("dit combien de points restent, et combien sont à corriger", () => {
    show(vi.fn(), alerts, 2);
    expect(screen.getByRole("button", { name: /3 à regarder · 2 à corriger/ })).toBeTruthy();
  });

  it("le survol ouvre la liste après un court délai, la sortie de la souris la referme", async () => {
    show();
    const wrapper = screen.getByRole("button", { name: /3 à regarder/ }).parentElement as HTMLElement;
    fireEvent.mouseEnter(wrapper);
    expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull(); // not at once
    expect(await screen.findByRole("region", { name: "Points à regarder" })).toBeTruthy();
    fireEvent.mouseLeave(wrapper);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull(), { timeout: 1500 });
  });

  it("la souris peut passer du bouton à la liste sans que celle-ci se ferme (WCAG 1.4.13)", async () => {
    show();
    const wrapper = screen.getByRole("button", { name: /3 à regarder/ }).parentElement as HTMLElement;
    fireEvent.mouseEnter(wrapper);
    const list = await screen.findByRole("region", { name: "Points à regarder" });
    fireEvent.mouseLeave(wrapper);
    fireEvent.mouseEnter(wrapper); // the list is inside the wrapper: entering it is entering the wrapper
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 600));
    });
    expect(screen.getByRole("region", { name: "Points à regarder" })).toBe(list);
  });

  it("un clic garde la liste ouverte malgré la sortie de la souris, un second clic la ferme", async () => {
    show();
    const button = screen.getByRole("button", { name: /3 à regarder/ });
    await userEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    fireEvent.mouseLeave(button.parentElement as HTMLElement);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 600));
    });
    expect(screen.getByRole("region", { name: "Points à regarder" })).toBeTruthy();
    await userEvent.click(button);
    expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull();
  });

  it("la croix et Échap ferment la liste épinglée", async () => {
    show();
    const button = screen.getByRole("button", { name: /3 à regarder/ });
    await userEvent.click(button);
    await userEvent.click(screen.getByRole("button", { name: "Fermer la liste" }));
    expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull();
    await userEvent.click(button);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull();
  });

  it("le clavier fait la même chose : Entrée ouvre et garde la liste", async () => {
    show();
    const button = screen.getByRole("button", { name: /3 à regarder/ });
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByRole("region", { name: "Points à regarder" })).toBeTruthy();
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("region", { name: "Points à regarder" })).toBeNull();
  });

  it("chaque alerte dit sa scène (numérotée à partir de 1), son étape, et ouvre la bonne étape et la bonne scène", async () => {
    const onOpen = vi.fn();
    show(onOpen);
    await userEvent.click(screen.getByRole("button", { name: /3 à regarder/ }));
    expect(screen.getByText(/Scène 3 · Voix/)).toBeTruthy();
    expect(screen.getByText("Assemblage")).toBeTruthy();
    await userEvent.click(screen.getAllByRole("button", { name: "Voir" })[0]);
    expect(onOpen).toHaveBeenCalledWith(alerts[0]);
  });

  it("« Pourquoi ? » ouvre la règle, et n'existe pas pour une alerte sans règle", async () => {
    show();
    await userEvent.click(screen.getByRole("button", { name: /3 à regarder/ }));
    const links = screen.getAllByRole("link", { name: /Pourquoi \?/ });
    expect(links).toHaveLength(2);
    expect(links[0].getAttribute("href")).toBe("https://example.org/sources");
    expect(links[0].getAttribute("target")).toBe("_blank");
  });

  it("n'est qu'une information : aucun bouton de validation n'en dépend", async () => {
    show();
    await userEvent.click(screen.getByRole("button", { name: /3 à regarder/ }));
    expect(screen.queryByRole("button", { name: /Valider/ })).toBeNull();
  });
});
