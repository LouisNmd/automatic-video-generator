import type { ReactNode } from "react";
import { Button } from "../../ui/Button";

/** What a person is placing on the image of the scene: one thing at a time, only after a click on its button (#482). */
export type Placing = "zones" | "beam" | "marks";

/** The frame of the scene while something is placed on it: what to do, the picture, and the way out. */
export function PlacingStage({ instruction, onDone, children }: { instruction: string; onDone: () => void; children: ReactNode }) {
  return (
    <div className="placing-stage small">
      <p className="placing-how" role="status">
        {instruction}
      </p>
      {children}
      <div className="actions">
        <Button size="small" variant="primary" onClick={onDone}>
          Terminé
        </Button>
      </div>
    </div>
  );
}
