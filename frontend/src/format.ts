/** French labels and small formatting helpers shared by the screens. */

/** The number a scene carries on screen: counted from 1 everywhere (the API and the files count from 0, #224). */
export const sceneNumber = (index: number): number => index + 1;

export const STEP_LABELS: Record<string, string> = {
  script: "Script",
  factcheck: "Vérification",
  voice: "Voix",
  visuals: "Images",
  captions: "Sous-titres",
  clips: "Clips",
  diagram: "Schéma",
  assemble: "Assemblage",
};

/** The steps of ``manifest.json``; « Schéma » is only a task and a cost. */
export const STEP_ORDER = Object.keys(STEP_LABELS).filter((step) => step !== "diagram");

export const STATUS_LABELS: Record<string, string> = {
  pending: "à faire",
  done: "fait",
  failed: "en échec",
};

export const PLATFORM_LABELS: Record<string, string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

/** "2026-12-01T10:05:00" → "1 déc. 2026, 10:05" (the date as written when it cannot be read). */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
}

/** 0.4 → "0,40 $" ; small amounts keep 3 decimals ("0,004 $"). */
export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  const digits = value !== 0 && Math.abs(value) < 0.01 ? 3 : 2;
  return `${value.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits })} $`;
}

export function formatEur(value: number): string {
  return `${value.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

export const megabytes = (bytes: number) => `${Math.round(bytes / 1_000_000)} Mo`;
