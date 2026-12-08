/** French labels and small formatting helpers shared by the screens. */

export const STEP_LABELS: Record<string, string> = {
  script: "Script",
  factcheck: "Vérification",
  voice: "Voix",
  visuals: "Images",
  captions: "Sous-titres",
  clips: "Clips",
  assemble: "Montage",
};

export const STEP_ORDER = Object.keys(STEP_LABELS);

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
