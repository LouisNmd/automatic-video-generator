/** French labels of the story beats and of the camera moves, shared by the script and the scene cards. */
export const BEAT_LABELS: Record<string, string> = {
  hook: "Accroche",
  context: "Contexte",
  stakes: "Enjeu",
  turn: "Retournement",
  payoff: "Chute",
};

export const CAMERA_LABELS: Record<string, string> = {
  static: "plan fixe",
  slow_push_in: "lente avancée",
  slow_pull_out: "lent recul",
  slow_pan: "lent panoramique",
  crash_zoom: "zoom brusque",
  // The moves the assembly really applies to a scene (#237).
  in: "avancée",
  out: "recul",
  left: "vers la gauche",
  right: "vers la droite",
  none: "aucun mouvement",
};

/** The families of hook the engine writes (what makes the viewer want to stay), in French. */
export const HOOK_FAMILY_LABELS: Record<string, string> = {
  defies_sense: "défie le bon sens",
  strange_gesture: "geste étrange",
  impossible_figure: "chiffre impossible",
  contradiction: "contradiction",
  effect_before_cause: "effet avant la cause",
  imminent_danger: "danger imminent",
  mysterious_object: "objet mystérieux",
  hidden_intent: "intention cachée",
  current: "accroche d'origine",
};

/** How an image set aside was obtained (#238). */
export const IMAGE_ORIGIN_LABELS: Record<string, string> = {
  generated: "générée",
  composed: "composée avec les calques",
  manuel: "déposée par vous",
};
