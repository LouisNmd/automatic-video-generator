import { expect, test } from "vitest";
import app from "./App.tsx?raw";

// The sidebar shows the app icon, from the one drawing, without changing the name of the title (#367).
test("the menu shows the decorative icon", () => {
  expect(app).toContain('import icon from "../../assets/icon/icon.svg"');
  expect(app).toContain('<img src={icon} alt="" width={28} height={28} />');
});
