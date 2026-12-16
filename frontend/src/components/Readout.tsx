import { memo } from "react";

// Eumbra's signature detail: scientific values read as instrument readouts. The figure is tabular
// mono, and a trailing unit (Å, Å², %, …) is split off and set in muted ink so the number leads.
const UNIT_RE = /^(.*\S)\s*(Å²|Å|nm|%|ms|s)$/;

export function splitUnit(value: string): [string, string | null] {
  const m = UNIT_RE.exec(value);
  return m ? [m[1], m[2]] : [value, null];
}

export const Readout = memo(function Readout({ value, className = "" }: { value: string; className?: string }) {
  const [figure, unit] = splitUnit(value);
  return (
    <span className={`readout ${className}`}>
      {figure}
      {unit && <span className="unit">{unit}</span>}
    </span>
  );
});
