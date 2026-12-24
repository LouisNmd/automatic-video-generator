import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import * as api from "../api/script";
import { FrenchField } from "./FrenchField";

const field = (props: Partial<Parameters<typeof FrenchField>[0]>) => (
  <FrenchField label="Apparence" value="A man" english="A man" run="r" fieldRef="look:roi" onChange={() => {}} {...props} />
);

it("folds the English under a French text", () => {
  render(field({ value: "Un homme", french: "Un homme" }));
  expect((screen.getByLabelText("Apparence") as HTMLTextAreaElement).value).toBe("Un homme");
  expect(screen.getByText("Texte envoyé pour les dessins")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Traduire en français" })).toBeNull();
});

it("asks for the French only on a click, and only on an untouched field", async () => {
  const translate = vi.spyOn(api, "translateFields").mockResolvedValue({ done: true });
  const done = vi.fn();
  const { rerender } = render(field({ onTranslated: done }));
  expect(translate).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Traduire en français" }));
  expect(translate).toHaveBeenCalledWith("r", ["look:roi"]);
  expect(done).toHaveBeenCalled();
  rerender(field({ value: "Un homme barbu" }));
  expect(screen.queryByRole("button", { name: "Traduire en français" })).toBeNull();
});
