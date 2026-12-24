import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "src/api/schema.d.ts"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { "react-hooks": reactHooks },
    rules: { ...reactHooks.configs.recommended.rules },
  },
  // Screens never write an address: every route of the local server is named once, in src/api/.
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/api/**", "src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        { selector: "Literal[value=/^\\/api\\//]", message: "Une adresse de l'API s'écrit dans src/api/." },
        { selector: "TemplateElement[value.raw=/^\\/api\\//]", message: "Une adresse de l'API s'écrit dans src/api/." },
      ],
    },
  },
  // A feature does not know the others: what two of them need goes to src/shared/, pages assemble them.
  {
    files: ["src/features/**/*.{ts,tsx}"],
    ignores: ["src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            { regex: "^\\.\\./(?!\\.\\./)", message: "Une fonctionnalité n'importe pas une autre : passez par src/shared/." },
            { regex: "(^|/)(features|pages)/", message: "Une fonctionnalité n'importe ni une autre ni une page." },
          ],
        },
      ],
    },
  },
  {
    files: ["src/shared/**/*.{ts,tsx}", "src/ui/**/*.{ts,tsx}", "src/api/**/*.ts"],
    ignores: ["src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        { patterns: [{ regex: "(^|/)(features|pages)/", message: "Le code partagé n'importe aucun écran." }] },
      ],
    },
  },
);
