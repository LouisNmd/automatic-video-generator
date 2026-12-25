import { useEffect } from "react";
import type { SceneView } from "../../api/client";

interface Keys {
  scenes: SceneView[];
  scene: SceneView | undefined;
  position: number;
  sheet: boolean;
  choose: (index: number) => void;
  onValidate?: (index: number) => void;
}

// Keyboard (#234): ← → change the scene, Espace plays or pauses, ⌘ Entrée validates. Nothing is paid by a key,
// and nothing happens while a field, a menu, a button (for Espace) or a dialog has the focus.
export function useSceneKeys({ scenes, scene, position, sheet, choose, onValidate }: Keys): void {
  const here = position >= 0 ? position : 0;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName ?? "";
      if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || target?.isContentEditable) return;
      if (document.querySelector('[role="dialog"], dialog[open]')) return;
      // An arrow that moved a mark being placed is used: it does not change the scene too (#482).
      if (event.altKey || sheet || event.defaultPrevented) return;
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        if (scene && !event.repeat) onValidate?.(scene.index);
      } else if (event.metaKey || event.ctrlKey) {
        return;
      } else if (event.key === "ArrowLeft" && here > 0) {
        event.preventDefault();
        choose(scenes[here - 1].index);
      } else if (event.key === "ArrowRight" && here < scenes.length - 1) {
        event.preventDefault();
        choose(scenes[here + 1].index);
      } else if (event.key === " " && tag !== "BUTTON" && tag !== "A") {
        const video = document.querySelector<HTMLVideoElement>(".scene-media video");
        if (!video) return;
        event.preventDefault();
        if (video.paused) void video.play();
        else video.pause();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
}
