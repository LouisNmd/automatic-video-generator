import { useId, useState } from "react";

interface Props {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  /** Words under the track, from the smallest value to the largest. */
  ticks: [string, string, string];
  /** What a screen reader says for a value (« 125 %, marqué »). */
  describe: (value: number) => string;
  format: (value: number) => string;
  disabled?: boolean;
  /** Called once, when the thumb is released (or a key is), never for each step of a drag. */
  onCommit: (value: number) => void;
}

/** The slider of the app, in the spirit of ``Field``: the shown value follows the finger, the save waits for it. */
export function Slider({ label, value, min, max, step, ticks, describe, format, disabled = false, onCommit }: Props) {
  const id = useId();
  const [live, setLive] = useState(value);
  // The server's value takes over when it changes (adjusted while rendering, not in an effect).
  const [given, setGiven] = useState(value);
  if (given !== value) {
    setGiven(value);
    setLive(value);
  }
  const commit = () => {
    if (live !== value) onCommit(live);
  };
  const share = `${((live - min) / (max - min)) * 100}%`;
  return (
    <div className="fx-range">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={live}
        disabled={disabled}
        aria-valuetext={describe(live)}
        style={{ "--p": share } as React.CSSProperties}
        onChange={(e) => setLive(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        onBlur={commit}
      />
      <output htmlFor={id}>{format(live)}</output>
      <span className="fx-ticks" aria-hidden="true">
        {ticks.map((t) => (
          <span key={t}>{t}</span>
        ))}
      </span>
    </div>
  );
}
