import { formatUsd } from "../../format";
import type { RunCtx } from "../../shared/useRun";
import { Button } from "../../ui/Button";

interface BarButton {
  /** The task this button started is running. */
  busy?: boolean;
  label: string;
  /** Returns the promise of its call, so the button shows the wait (#437). */
  onClick: () => unknown;
  disabled?: boolean;
  /** This button assembles the video. */
  assembles?: boolean;
}

/** What the bar shows for the stage in front of the person: one main action, the others on its left, a reason when it cannot start. */
export interface BarPlan {
  primary: BarButton | null;
  secondary: BarButton[];
  /** Why the main action is disabled, or what the stage waits for (always text, never a colour only). */
  why: string | null;
}

/** The bar of « Scènes »: draw while an image is missing, else assemble; validating a scene is only a mark. */
function boardPlan(
  r: RunCtx,
  { waiting, relaunch }: { waiting: string | null; relaunch: (label: string) => BarButton },
): BarPlan {
  const { busy, currentState: state } = r;
  const assemble = r.stages.find((s) => s.stage === "assemble");
  // The assembly is locked while an earlier stage is not validated (a script edited after its validation, say):
  // the bar says which one and takes the person there, instead of a grey button with no reason (#283).
  const blocker =
    r.stages.find((s) => !["keyframes", "clips", "assemble", "publish"].includes(s.stage) && !passed(s)) ?? null;
  const missing = r.detail.readiness?.missing_images ?? [];
  const scenes = r.detail.scenes ?? [];
  const shown = scenes.find((s) => s.index === r.sceneIndex) ?? null;
  const validated =
    !!shown && Object.values(shown.states ?? {}).every((p) => p.status === "validated" || p.status === "skipped");
  const mark: BarButton[] =
    shown && !validated && !r.sheet
      ? [{ label: `Valider la scène ${shown.index + 1}`, onClick: () => r.validateScene(shown.index), disabled: busy }]
      : [];
  const back: BarButton[] =
    r.sheet && shown
      ? [{ label: `Revenir à la scène ${shown.index + 1}`, onClick: () => r.setSheet(false), disabled: false }]
      : [];
  const hint = "Raccourcis : ← → changent de scène, ⌘ Entrée assemble, Espace lance la lecture.";

  const drawing = state && r.current === "keyframes" && r.canRun;
  if (missing.length > 0) {
    const first: BarButton = {
      label: `Aller à la scène ${missing[0] + 1}`,
      onClick: () => r.setSceneIndex(missing[0]),
      disabled: busy,
    };
    const names = missing.map((i) => i + 1).join(", ");
    const why = waiting ?? `Image manquante : ${missing.length > 1 ? "scènes" : "scène"} ${names}.`;
    return drawing
      ? { primary: relaunch(state.status === "ready" ? "Lancer" : "Relancer"), secondary: [first, ...mark], why }
      : { primary: first, secondary: mark, why };
  }
  const redraw = drawing ? [relaunch("Relancer")] : [];
  if (blocker) {
    const how = blocker.status === "stale" ? "à revalider" : blocker.status === "to_validate" ? "à valider" : "à faire";
    return {
      primary: { label: `Aller à l'étape « ${blocker.label} »`, onClick: () => r.go(blocker.stage), disabled: busy },
      secondary: [...redraw, ...back, ...mark],
      why:
        waiting ??
        `L'assemblage est verrouillé : l'étape « ${blocker.label} » est ${how}${
          blocker.stale_reason ? ` (${blocker.stale_reason})` : ""
        }.`,
    };
  }
  const assembleButton: BarButton = {
    assembles: true,
    label: "Assembler la vidéo · gratuit",
    onClick: () => r.runStage("assemble").then(() => r.go("assemble")),
    disabled: busy,
  };
  const made =
    !!r.detail.final &&
    !r.detail.assembly_outdated &&
    (assemble?.status === "to_validate" || assemble?.status === "validated");
  const goAssemble: BarButton = { label: "Passer à l'assemblage", onClick: () => r.go("assemble"), disabled: busy };
  return {
    primary: made ? goAssemble : assembleButton,
    secondary: [...(made ? [assembleButton] : []), ...redraw, ...back, ...mark],
    why: waiting ?? hint,
  };
}

/** A stage that holds nothing back: the images and the animation never do (#481). */
const passed = (s: { stage: string; status: string }) =>
  s.stage === "keyframes" || s.stage === "clips" || s.status === "validated" || s.status === "skipped";

/**
 * The actions of the stage shown (#227). The server says which stage is in which state; this only maps a state to
 * the buttons of the table of the ticket: « Lancer » / « Relancer » is the main action while the stage is
 * `ready`, `failed` or `stale`, « Valider… » while it is `to_validate`.
 */
export function barPlan(r: RunCtx): BarPlan {
  return withDiagram(r, emptyNever(r));
}

/**
 * « Schéma animé » (#516): while the sheets are missing or behind, preparing them is the main action and assembling
 * stays free beside it. The bar always says which scenes would have no diagram before the video is assembled.
 */
function withDiagram(r: RunCtx, plan: BarPlan): BarPlan {
  const diagram = r.diagram;
  if (!diagram || (r.current === "assemble" && r.currentState?.status === "validated")) return plan;
  const assemble = [plan.primary, ...plan.secondary].find((b) => b?.assembles);
  if (!assemble) return plan;
  const why = [plan.why, diagram.notice].filter(Boolean).join(" ") || null;
  if (diagram.state !== "never" && diagram.state !== "outdated") return { ...plan, why };
  const never = diagram.state === "never";
  const count = diagram.outdated?.length ?? 0;
  const scenes = count ? ` (${count} scène${count > 1 ? "s" : ""})` : "";
  const price = diagram.usd_high ? ` · ~${formatUsd(diagram.usd_high)}` : "";
  const prepare: BarButton = {
    label: (never ? "Préparer le schéma" : `Mettre à jour le schéma${scenes}`) + price,
    onClick: () => r.prepareDiagram(),
    busy: r.working("diagram"),
    disabled: r.busy,
  };
  const others = [plan.primary, ...plan.secondary].filter((b): b is BarButton => !!b);
  return {
    primary: prepare,
    secondary: others.map((b) => (b === assemble && never ? { ...b, label: "Assembler sans schéma · gratuit" } : b)),
    why,
  };
}

function emptyNever(r: RunCtx): BarPlan {
  const plan = stagePlan(r);
  if (!r.current || !r.currentState || plan.primary || plan.secondary.length || plan.why) return plan;
  // The bar is never empty (#480): a stage with nothing left to do leads to the next one.
  const at = r.stages.findIndex((s) => s.stage === r.current);
  const next = r.stages.slice(at + 1).find((s) => s.status !== "skipped") ?? null;
  return {
    primary: next
      ? { label: `Passer à l'étape « ${next.label} »`, onClick: () => r.go(next.stage), disabled: r.busy }
      : null,
    secondary: [],
    why: r.busy ? "Les actions reviennent à la fin de la tâche en cours." : "Étape validée.",
  };
}

function stagePlan(r: RunCtx): BarPlan {
  const {
    current,
    currentState: state,
    busy,
    detail,
    runCost,
  } = r;
  const none: BarPlan = { primary: null, secondary: [], why: null };
  if (!current || !state) return none;
  const price = runCost?.paid ? ` · ${formatUsd(runCost.usd_high)}` : "";
  const waiting = busy
    ? "Les actions reviennent à la fin de la tâche en cours."
    : null;
  const secondary: BarButton[] = [];
  const validate = (label: string, accept = false): BarButton => ({
    label,
    onClick: () => r.validateCurrent(accept),
    disabled: busy,
  });
  const stepOf = ({ keyframes: "visuals", cast: "visuals", voice: "voice", factcheck: "factcheck", hook: "hook", script: "script", assemble: "assemble", clips: "clips" } as Record<string, string>)[current] ?? current;
  const relaunch = (label: string): BarButton => ({
    busy: r.working(stepOf),
    label: label + price,
    onClick: () => r.runStage(current),
    disabled: busy,
  });

  if (current === "publish") {
    if (state.status === "locked")
      return { ...none, why: "Validez d'abord l'assemblage." };
    // « Terminer » is never blocked: a platform left undone is the person's choice (#232).
    return {
      primary: {
        label: "Terminer",
        onClick: () => {
          window.location.hash = "#/";
        },
        disabled: false,
      },
      secondary: [],
      why: "Publiez à la main : l'application n'envoie rien. Marquez ensuite chaque plateforme comme publiée.",
    };
  }
  const before = r.inBoard ? r.scenesBlocker : null;
  if (before && (state.status === "locked" || !r.showBoard)) {
    return {
      primary: { label: `Aller à l'étape « ${before.label} »`, onClick: () => r.go(before.stage), disabled: busy },
      secondary: [],
      why: `Validez d'abord « ${before.label} ».`,
    };
  }
  if (state.status === "locked") {
    const at = r.stages.findIndex((s) => s.stage === current);
    const first = r.stages.slice(0, Math.max(at, 0)).find((s) => !passed(s));
    const missing = current === "assemble" ? (detail.readiness?.missing_images ?? []) : [];
    if (!first && missing.length > 0)
      return {
        primary: { label: "Aller à l'étape « Scènes »", onClick: () => r.go("keyframes"), disabled: busy },
        secondary: [],
        why: waiting ?? `Image manquante : ${missing.length > 1 ? "scènes" : "scène"} ${missing.map((i) => i + 1).join(", ")}.`,
      };
    if (!first) return { ...none, why: "Validez d'abord l'étape précédente." };
    return {
      primary: { label: `Aller à l'étape « ${first.label} »`, onClick: () => r.go(first.stage), disabled: busy },
      secondary: [],
      why: waiting ?? `Validez d'abord « ${first.label} ».`,
    };
  }
  if (state.status === "skipped" && current === "mood")
    return { ...none, why: "Les personnages sont déjà dessinés : rien à valider ici. Les réglages restent modifiables." };
  if (state.status === "skipped")
    return { ...none, why: "Cette étape ne s'applique pas à cette vidéo." };
  if (state.status === "running")
    return { ...none, why: "L'étape est en cours." };

  const canValidate = r.canValidate;
  const canRun = r.canRun;

  // Scene board: the video is assembled from here, without validating any scene (#481).
  if (r.inBoard && !r.showBoard)
    return {
      ...none,
      why: r.boardMode ? "Les scènes ne sont pas encore là : voir le message ci-dessus." : "Cette vidéo ne peut plus être modifiée ici.",
    };
  if (r.inBoard) {
    const board = boardPlan(r, { waiting, relaunch });
    // Drawn by the chain and not read (#528): the mark is given from here.
    if (!state.auto || state.status !== "validated") return board;
    return { ...board, secondary: [validate("Valider les images"), ...board.secondary] };
  }
  if (state.auto && state.status === "validated" && current !== "assemble")
    return { primary: validate("Valider"), secondary, why: waiting ?? "Fait automatiquement, non relu." };
  if (
    current === "voice" &&
    (state.status === "to_validate" || state.status === "validated")
  ) {
    // The whole take is read at once: redoing it is paid and says so before it starts.
    secondary.push({
      label: "Refaire la voix",
      busy: r.working("voice"),
      disabled: busy,
      onClick: () =>
        r.runAction(
          { action: "regenerate", step: "voice" },
          "Refaire la voix",
          "La voix est lue d'une seule prise : c'est toute la voix qui sera refaite, pas seulement une scène.",
        ),
    });
  }
  if (current === "script")
    secondary.push({
      label: "Relire",
      busy: r.working("review"),
      onClick: () => r.reviewScript(),
      disabled: busy,
    });

  if (current === "assemble") {
    // Reassembling is always possible once a video exists: free, after an update of the app too (#480).
    const again: BarButton = {
      ...relaunch("Réassembler"),
      label: `Réassembler${detail.old_montage ? " (nouveau montage)" : ""}${price || " · gratuit"}`,
      assembles: true,
    };
    const published = detail.published?.length ? "La vidéo déjà publiée ne change pas." : null;
    const because = (reason: string | null) => waiting ?? ([reason, published].filter(Boolean).join(" ") || null);
    if (state.status === "ready")
      return {
        primary: { ...relaunch(""), label: "Assembler la vidéo · gratuit", assembles: true },
        secondary,
        why: because(null),
      };
    if (state.status === "validated" && state.auto)
      return {
        primary: validate("Valider et passer à la publication"),
        secondary: [again, ...secondary],
        why: because("Fait automatiquement, non relu."),
      };
    if (state.status === "validated")
      return {
        primary: { label: "Passer à la publication", onClick: () => r.go("publish"), disabled: busy },
        secondary: [again, ...secondary],
        why: because(null),
      };
    if (canValidate && state.status === "to_validate" && detail?.assembly_outdated) {
      // The server says what changed after the assembly (#230, #504): redo the video first.
      return {
        primary: again,
        secondary: [validate("Valider tel quel"), ...secondary],
        why: because(detail.outdated_reason ?? null),
      };
    }
    if (canValidate && state.status === "to_validate") {
      return {
        primary: validate("Valider et passer à la publication"),
        secondary: [again, ...secondary],
        why: because(null),
      };
    }
    return {
      primary: canRun ? again : null,
      secondary: canValidate ? [validate("Valider tel quel")] : [],
      why: because(state.stale_reason ? `À réassembler : ${state.stale_reason}.` : null),
    };
  }

  if (current === "hook") {
    // Finalists are on screen and none is chosen: searching again is paid, never the main button (#464).
    if (
      r.detail.hook_to_choose &&
      (state.status === "ready" || state.status === "failed")
    ) {
      return {
        primary: null,
        secondary: [relaunch("Proposer d'autres accroches"), ...secondary],
        why:
          waiting ??
          "Choisissez une accroche ci-dessus, ou gardez l'actuelle.",
      };
    }
    if (state.status === "ready") {
      return {
        primary: relaunch("Chercher des accroches"),
        secondary,
        why:
          waiting ?? "Vous pouvez aussi garder l'accroche actuelle, plus bas.",
      };
    }
    const rest = canRun ? [relaunch("Proposer d'autres accroches")] : [];
    if (state.status === "to_validate") {
      return {
        primary: validate("Valider l'accroche"),
        secondary: [relaunch("Proposer d'autres accroches"), ...secondary],
        why: waiting,
      };
    }
    return {
      primary: rest[0] ?? null,
      secondary: canValidate ? [validate("Valider l'accroche")] : [],
      why: waiting,
    };
  }

  if (
    current === "factcheck" &&
    canValidate &&
    (detail.factcheck?.false_count ?? 0) > 0
  ) {
    return {
      primary: { ...validate("Valider"), disabled: true },
      secondary: [
        validate("Maintenir le texte", true),
        {
          label: "Corriger le script",
          onClick: () => r.go("script"),
          disabled: busy,
        },
      ],
      why:
        waiting ??
        "Une affirmation est jugée fausse : corrigez le script ou maintenez le texte.",
    };
  }

  if (state.status === "to_validate") {
    return {
      primary: validate("Valider"),
      secondary,
      why: waiting,
    };
  }
  // Stale or to redo: the stage is started again (the server redoes only what changed); validating as it is stays possible.
  if (canRun) {
    return {
      primary: relaunch(state.status === "ready" ? "Lancer" : "Relancer"),
      secondary: [
        ...(canValidate ? [validate("Valider tel quel")] : []),
        ...secondary,
      ],
      why: waiting,
    };
  }
  return {
    primary: canValidate ? validate("Valider") : null,
    secondary,
    why: waiting,
  };
}

/** The fixed bar at the bottom of the « Vidéo » page: secondary actions on the left, the one main action on the right. */
export function ActionBar({ r }: { r: RunCtx }) {
  if (r.stages.length === 0) return null;
  const plan = barPlan(r);
  if (!plan.primary && plan.secondary.length === 0 && !plan.why) return null;
  return (
    <section className="action-bar" aria-label="Actions de l'étape">
      <div className="action-bar-inner">
        <div className="action-bar-left">
          {plan.secondary.map((b) => (
            <Button
              key={b.label}
              busy={b.busy}
              disabled={b.disabled}
              onClick={b.onClick}
            >
              {b.label}
            </Button>
          ))}
          {plan.why ? <span className="small muted">{plan.why}</span> : null}
        </div>
        {plan.primary ? (
          <Button variant="primary"
            busy={plan.primary.busy}
            disabled={plan.primary.disabled}
            onClick={plan.primary.onClick}
          >
            {plan.primary.label}
          </Button>
        ) : null}
      </div>
    </section>
  );
}
