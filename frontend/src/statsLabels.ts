/** French names of the metrics, in the order the server gives them (the keys are the platforms' own names). */
export const METRIC_LABELS: Record<string, string> = {
  views: "Vues",
  engagedViews: "Vues engagées",
  averageViewDuration: "Durée moyenne de visionnage (s)",
  averageViewPercentage: "Part regardée en moyenne (%)",
  likes: "J'aime",
  shares: "Partages",
  subscribersGained: "Abonnés gagnés",
  reach: "Personnes atteintes",
  ig_reels_avg_watch_time: "Temps moyen de visionnage (ms)",
  reels_skip_rate: "Taux de passage",
  comments: "Commentaires",
  saved: "Enregistrements",
};

/** A missing value is « indisponible », never an error and never a zero. */
export function metricText(value: number | null | undefined): string {
  return value === null || value === undefined ? "indisponible" : value.toLocaleString("fr-FR", { maximumFractionDigits: 2 });
}
