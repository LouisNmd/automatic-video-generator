import { cleanup, render, screen } from "@testing-library/react";
import { ConfirmProvider } from "../components/Confirm";
import { NewVideoPage } from "./NewVideoPage";

afterEach(() => cleanup());

test("the new video page says that only the script is written, then every stage is validated", () => {
  render(
    <ConfirmProvider>
      <NewVideoPage />
    </ConfirmProvider>,
  );
  expect(screen.getByText(/Seul le script est écrit/)).toBeTruthy();
});
