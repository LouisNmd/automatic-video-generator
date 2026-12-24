/// <reference types="vite/client" />
// #466: nothing the person fills in is asked in English.
const sources = import.meta.glob("./**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

describe("saisie en français", () => {
  it("n'annonce « En anglais » sur aucun champ", () => {
    const asking = Object.entries(sources)
      .filter(([path, code]) => !path.includes(".test.") && /hint=["{][^\n]*[Ee]n anglais/.test(code))
      .map(([path]) => path);
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    expect(asking).toEqual([]);
  });
});
