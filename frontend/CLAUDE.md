# frontend/: React + TypeScript + Vite + Vitest

## Layout (#450, checked by ESLint)
`src/api/` (one module per domain: the only place an API address is written) · `src/ui/` (components) · `src/shared/` (used by several screens) · `src/features/<name>/` (imports no other feature) · `src/pages/` (screens assembling several). API types are generated (`npm run gen:openapi && npm run gen:types`); CI fails when stale.

## Safari 15
Vite target `safari15`; no `color-mix()`, `:has()`, container queries, CSS layers or nesting (`src/compat.test.ts`). No chart library: hand-drawn SVG.

## Look (#411)
Read `docs/charte-graphique.md` before touching a screen: controls and dialogs from `src/ui/`, colours from `tokens.css`, never hand-written (`guard.test.ts`); `#/composants` shows them all. Fields use `Field` and `TextArea`. All text in French.

## Behaviour
- The front shows what the server says and computes nothing (stage states, costs, staleness).
- Every editor with a draft calls `useUnsaved` (`shared/drafts.ts`; scene drafts: `sceneDrafts`), and `confirmLeave()` runs **before** any validation, launch or stage change (#311).
- « Valider » only validates; the price of a paid stage is on its « Lancer » button; never chain a launch behind a validation (#292).
- One primary action per stage, in the bottom bar (`features/runs/ActionBar.tsx`); a disabled button says why.
- « Scènes » shows one scene at a time; keyboard shortcuts never launch a paid action.
- Accessibility: state written with symbol and text, content on hover also reachable by click and keyboard.

- `RunDetail.quality` is the single alert list (#228): a `blocking` one is also written as a line, never in a hover only.
- « Tout faire d'une traite » (#528): `features/runs/AutoBanner.tsx` shows the server's view; a stage with `auto` is never written « validée » (stepper, stage head, bar offers « Valider »); « Publication » opens at the end only if that video is on screen.
- « Publication » (#232): reminder ticks live in `localStorage` only; « Terminer » is never blocked.

## Checks
`npm run lint`, `npm run typecheck`, `npm test`, `npm run build`.
