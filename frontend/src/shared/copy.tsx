import { useState } from "react";
import { copyToClipboard } from "../api/publish";
import { Button } from "../ui/Button";

/** Copy through the app (``pbcopy``), then the browser's clipboard, then the old ``execCommand`` way. */
export async function copyText(text: string): Promise<boolean> {
  try {
    const answer = await copyToClipboard<{ done: boolean }>(text);
    if (answer.done) return true;
  } catch {
    /* fall back to the browser */
  }
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall back to execCommand */
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    return typeof document.execCommand === "function" && document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

export function CopyButton({ text, label = "Copier" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <Button
      onClick={async () => {
        setState((await copyText(text)) ? "copied" : "failed");
        window.setTimeout(() => setState("idle"), 2500);
      }}
    >
      {state === "copied" ? "Copié ✓" : state === "failed" ? "Copie impossible : sélectionnez le texte" : label}
    </Button>
  );
}
