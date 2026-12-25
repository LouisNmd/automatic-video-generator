import { useState } from "react";
import type { RunDetail, ScriptSaved } from "../api/client";
import { checkScript, saveScript } from "../api/script";
import { testVoice, voiceSampleUrl } from "../api/voices";
import { useConfirm, useConfirmText, withConfirmation } from "./Confirm";
import { spokenText } from "./Editors";
import { Button } from "../ui/Button";
import { Select } from "../ui/inputs";
import { finished } from "../waitJob";

type Scene = NonNullable<RunDetail["scenes"]>[number];

/** The intonation of one scene (#499): chosen before the voice is paid, and heard on its sentence alone. */
export function DeliveryPicker({
  detail,
  scene,
  busy,
  beforeSave,
  onSaved,
}: {
  detail: RunDetail;
  scene: Scene;
  busy: boolean;
  beforeSave?: () => Promise<boolean>;
  onSaved?: (result: ScriptSaved) => void;
}) {
  const ask = useConfirm();
  const askText = useConfirmText();
  const [sample, setSample] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const delivery = scene.delivery ?? "neutral";

  const choose = async (value: string) => {
    setError(null);
    setSample(null);
    const patch = { scenes: [{ index: scene.index, delivery: value }] };
    try {
      // The price is said at the choice, before anything is written.
      const { voice } = await checkScript(detail.id, patch);
      if (voice && !voice.silent && !(await askText("Changer l'intonation ?", voice.message, "Changer"))) return;
      if (beforeSave && !(await beforeSave())) return;
      onSaved?.(await saveScript(detail.id, patch));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const listen = async () => {
    setError(null);
    setListening(true);
    try {
      const job = await withConfirmation(ask, "Écouter la phrase", (confirmed) =>
        testVoice({ text: spokenText(scene.text), delivery, confirmed }),
      );
      if (!job) return;
      const done = await finished(job.id);
      const name = (done.result as { sample?: string } | null)?.sample;
      if (done.status !== "done" || !name) throw new Error(done.error?.message ?? "Écoute impossible");
      setSample(voiceSampleUrl(name));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setListening(false);
    }
  };

  return (
    <div className="delivery">
      <label>
        Intonation{" "}
        <Select value={delivery} disabled={busy} onChange={(e) => void choose(e.target.value)}>
          {(detail.deliveries ?? []).map((choice) => (
            <option key={choice.id} value={choice.id}>
              {choice.label}
            </option>
          ))}
        </Select>
      </label>
      <Button disabled={busy || listening} onClick={() => listen()}>
        {listening ? "Lecture en préparation…" : "Écouter avec cette intonation"}
      </Button>
      {sample ? <audio controls autoPlay src={sample} /> : null}
      {error ? <p className="error small">{error}</p> : null}
    </div>
  );
}

/** What the voice step recalls: the scenes that are not neutral. */
export function DeliveryRecall({ detail }: { detail: RunDetail }) {
  const labels = new Map((detail.deliveries ?? []).map((c) => [c.id, c.label]));
  const played = (detail.scenes ?? []).filter((s) => s.delivery && s.delivery !== "neutral");
  if (!played.length) return null;
  return (
    <p className="small muted">
      {detail.delivery_supported === false
        ? "Intonations ignorées : le modèle de voix utilisé, ou la voix de secours, ne les joue pas."
        : `Intonations : ${played.map((s) => `scène ${s.index + 1}, ${labels.get(s.delivery ?? "")}`).join(" ; ")}.`}
    </p>
  );
}
