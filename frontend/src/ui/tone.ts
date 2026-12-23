export type Tone = "neutral" | "ok" | "attention" | "error";

/** The shape that goes with a tone, so a state is never told by its colour alone. */
export const GLYPHS: Record<Tone, string> = { neutral: "", ok: "✓", attention: "⚠︎", error: "✕" };
